"""Bounded OpenStreetMap discovery; independent of route calculation."""
from datetime import date
import logging
import math
import re
from uuid import uuid4

import requests

from opening_hours import opening_hours_to_time_windows


ENDPOINT = "http://overpass/api/interpreter"
MAX_RESULTS = 500
QUERY_TIMEOUT_SECONDS = 60
logger = logging.getLogger(__name__)

# Exact category aliases supplement literal name/brand/operator searches.
ALIASES = {
    ("shop", "bakery"): ("bakery", "bäckerei", "boulangerie", "panetteria"),
    ("shop", "farm"): ("farm", "farm shop", "hofladen", "vente à la ferme", "spaccio agricolo"),
    ("shop", "butcher"): ("butcher", "metzgerei", "boucherie", "macelleria"),
    ("shop", "cheese"): ("cheese", "cheese shop", "käserei", "fromagerie", "formaggeria"),
    ("shop", "supermarket"): ("supermarket", "supermarkt", "supermarché", "supermercato"),
    ("shop", "greengrocer"): ("greengrocer", "fruit and vegetables", "obst und gemüse", "primeur", "fruttivendolo"),
    ("shop", "deli"): ("deli", "delicatessen", "feinkost", "épicerie fine", "gastronomia"),
    ("shop", "chocolate"): ("chocolate", "schokolade", "chocolaterie", "cioccolateria"),
    ("shop", "wine"): ("wine", "wein", "caviste", "enoteca"),
    ("shop", "florist"): ("florist", "blumenladen", "fleuriste", "fiorista"),
    ("amenity", "restaurant"): ("restaurant", "ristorante"),
    ("amenity", "cafe"): ("cafe", "café", "kaffee", "caffè"),
    ("amenity", "marketplace"): ("market", "markt", "marché", "mercato"),
    ("amenity", "pharmacy"): ("pharmacy", "apotheke", "pharmacie", "farmacia"),
    ("tourism", "museum"): ("museum", "musée", "museo"),
}


def normalize_query(query):
    return " ".join(query.casefold().split())


def _number(value):
    return type(value) in (int, float) and -1e308 <= value <= 1e308 and math.isfinite(value)


def _cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _on_segment(a, b, point):
    return (abs(_cross(a, b, point)) < 1e-14
            and min(a[0], b[0]) <= point[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= point[1] <= max(a[1], b[1]))


def _intersects(a, b, c, d):
    return (any(_on_segment(p, q, pt) for p, q, pt in
                ((a, b, c), (a, b, d), (c, d, a), (c, d, b)))
            or (_cross(a, b, c)*_cross(a, b, d) < 0
                and _cross(c, d, a)*_cross(c, d, b) < 0))


def validate_area(bounds, polygon=None):
    if len(bounds) != 4 or not all(_number(v) for v in bounds):
        raise ValueError("Invalid search bounds")
    south, west, north, east = bounds
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("Invalid search bounds; use a non-wrapped visible map area")
    if polygon is None:
        return None
    if (not 3 <= len(polygon) <= 1000
            or any(not isinstance(p, (list, tuple)) or len(p) != 2
                   or not all(_number(v) for v in p)
                   or not (south <= p[0] <= north and west <= p[1] <= east)
                   for p in polygon)):
        raise ValueError("Invalid search polygon")
    points = [(round(lat, 7), round(lon, 7)) for lat, lon in polygon]
    if points[0] == points[-1]:
        points.pop()
    if len(points) < 3 or len(set(points)) != len(points):
        raise ValueError("Invalid search polygon; draw a non-crossing outline")
    # Translate the area calculation to avoid cancellation at small zoom scales.
    area = sum(_cross(points[0], a, b) for a, b in zip(points, points[1:] + points[:1]))
    if abs(area) < 1e-14:
        raise ValueError("Invalid search polygon; draw a larger outline")
    for i, a in enumerate(points):
        b = points[(i+1) % len(points)]
        for j in range(i+2, len(points)):
            if i == 0 and j == len(points)-1:
                continue
            if _intersects(a, b, points[j], points[(j+1) % len(points)]):
                raise ValueError("Invalid search polygon; draw a non-crossing outline")
    return points


def _quote(value):
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _literal_pattern(value):
    # Overpass uses a regex inside a quoted string, not Python's regex syntax.
    # Only escape POSIX regex metacharacters, then escape the QL string itself.
    return _quote("".join("\\" + ch if ch in r"\.^$|?*+()[]{}" else ch for ch in value))


def build_query(query, bounds, polygon=None):
    return _build_query(query, bounds, validate_area(bounds, polygon))


def _build_query(query, bounds, points):
    """Build a provider query from an already validated search area."""
    literal_query = " ".join(query.split())
    if not literal_query or len(literal_query) > 120 or any(ord(ch) < 32 for ch in literal_query):
        raise ValueError("Enter a search term of at most 120 characters")
    area = ",".join(f"{v:.7f}" for v in bounds)
    if points is not None:
        area = 'poly:"' + " ".join(f"{lat:.7f} {lon:.7f}" for lat, lon in points) + '"'
    # Case folding can change the spelling (e.g. Straße -> strasse).
    # Preserve literal provider patterns and let Overpass handle case matching.
    pattern = _literal_pattern(literal_query)
    normalized_query = normalize_query(literal_query)
    clauses = [f'nwr["{key}"~"{pattern}",i]({area});' for key in ("name", "brand", "operator")]
    # Any literal OSM category is searchable, including category values that
    # do not occur in our multilingual aliases. Avoid broad regex tag scans.
    category = normalized_query.replace(" ", "_")
    if re.fullmatch(r"[a-z0-9_:-]+", category):
        clauses.extend(f'nwr["{key}"="{category}"]({area});'
                       for key in ("shop", "amenity", "tourism", "craft"))
    clauses.extend(f'nwr["{key}"="{value}"]({area});'
                   for (key, value), aliases in ALIASES.items() if normalized_query in aliases)
    return f"[out:json][timeout:{QUERY_TIMEOUT_SECONDS}];(" + "".join(dict.fromkeys(clauses)) + f");out center {MAX_RESULTS + 1};"


def parse_hours(value):
    """Convert a conservative weekly subset; never guess unsupported OSM rules."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    days = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    if value == "24/7":
        return [{"days": list(names), "times": ["00:00-24:00"]}]
    day = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
    span = day + rf"(?:\s*-\s*{day})?"
    day_list = span + rf"(?:\s*,\s*{span})*"
    schedule = [[] for _ in days]
    used = set()
    explicitly_closed = set()
    for rule in value.split(";"):
        match = re.fullmatch(rf"\s*(?:({day_list})\s+)?(off|closed|[0-9:, -]+)\s*", rule)
        if not match:
            return None
        selected = set(range(7)) if match[1] is None else set()
        if match[1] is not None:
            for part in re.split(r"\s*,\s*", match[1]):
                ends = re.split(r"\s*-\s*", part)
                first, last = days.index(ends[0]), days.index(ends[-1])
                selected.update((first + i) % 7 for i in range((last-first) % 7 + 1))
        # Reject overriding rules instead of guessing rule precedence.
        if selected & used:
            return None
        used.update(selected)
        if match[2] in ("off", "closed"):
            explicitly_closed.update(selected)
            continue
        for interval in match[2].split(","):
            m = re.fullmatch(r"\s*(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2})\s*", interval)
            if not m:
                return None
            h, minute, end_h, end_m = map(int, m.groups())
            if h > 23 or minute > 59 or end_h > 24 or end_m > 59 or (end_h == 24 and end_m):
                return None
            start, end = h*60+minute, end_h*60+end_m
            if start == end:
                return None
            for index in selected:
                schedule[index].append(f"{h:02}:{minute:02}-{end_h:02}:{end_m:02}" if end > start else f"{h:02}:{minute:02}-24:00")
                if end < start and end:
                    schedule[(index+1) % 7].append(f"00:00-{end_h:02}:{end_m:02}")
    if any(schedule[index] for index in explicitly_closed):
        return None
    result = [{"days": [names[i]], "times": sorted(times)} for i, times in enumerate(schedule) if times]
    try:
        # Shared validation checks every recurring weekday for overlap.
        opening_hours_to_time_windows(result, date(2026, 1, 1))
    except ValueError:
        return None
    return result or None


def normalize_element(element):
    if not isinstance(element, dict):
        return None
    tags = element.get("tags", {})
    if not isinstance(tags, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in tags.items()):
        return None

    def tag(key):
        return tags.get(key, "").strip()

    name = tag("name") or tag("brand") or tag("operator")
    kind, key = element.get("type"), element.get("id")
    if not name or kind not in ("node", "way", "relation") or type(key) is not int or key <= 0:
        return None
    point = element if kind == "node" else element.get("center", {})
    if not isinstance(point, dict):
        return None
    lat, lon = point.get("lat"), point.get("lon")
    if not (_number(lat) and _number(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    # A partial street/city is provenance, not a distinct destination address.
    street = " ".join(filter(None, (tag("addr:street"), tag("addr:housenumber"))))
    city = " ".join(filter(None, (tag("addr:postcode"), tag("addr:city"))))
    location = f"{street}, {city}" if tag("addr:street") and tag("addr:housenumber") and tag("addr:city") else f"{lon},{lat}"
    record = {
        "id": str(uuid4()), "name": name, "location": location, "draft": True,
        "coordinates": {"latitude": lat, "longitude": lon, "location": location, "source": "OpenStreetMap"},
        "provider_ids": {"osm": f"{kind}/{key}"},
        "provenance": {"source": "OpenStreetMap", "osm_tags": tags},
    }
    website = tag("website") or tag("contact:website")
    if website:
        record["website"] = website
    raw_hours = tag("opening_hours")
    if raw_hours:
        record["notes"] = "OSM opening hours (unverified): " + raw_hours
        hours = parse_hours(raw_hours)
        if hours:
            # Retain a usable conversion but do not silently promote unverified
            # provider hours into route-planning eligibility.
            record["opening_hours"] = hours
    category = next((tag(k) for k in ("shop", "amenity", "tourism", "craft") if tag(k)), None)
    if category:
        record["tags"] = [category]
    return record


def contains(polygon, lat, lon):
    point = (lat, lon)
    inside = False
    for i, (a, b) in enumerate(polygon):
        c, d = polygon[i-1]
        if _on_segment((a, b), (c, d), point):
            return True
        if (a > lat) != (c > lat) and lon < (d-b)*(lat-a)/(c-a)+b:
            inside = not inside
    return inside


def discover(query, bounds, polygon=None, endpoint=ENDPOINT):
    # Only validate the original vertices against the original bounds. The
    # validated vertices are rounded for OSM precision and may round outward.
    polygon = validate_area(bounds, polygon)
    overpass_query = _build_query(query, bounds, polygon)
    logger.debug("Overpass query: %s", overpass_query)
    response = requests.post(endpoint, data={"data": overpass_query}, timeout=(5, QUERY_TIMEOUT_SECONDS + 15))
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        logger.warning("Invalid Overpass JSON: status=%s body=%r", response.status_code, response.text[:1000])
        raise RuntimeError("Invalid Overpass response; see backend logs") from exc
    if isinstance(payload, dict) and payload.get("remark"):
        logger.warning("Overpass remark: %s", str(payload["remark"])[:2000])
        raise RuntimeError("Overpass returned an incomplete response; narrow the area or retry")
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        logger.warning("Unexpected Overpass response: status=%s body=%r", response.status_code, response.text[:1000])
        raise RuntimeError("Invalid Overpass response; see backend logs")
    elements = payload["elements"]
    truncated = len(elements) > MAX_RESULTS
    south, west, north, east = bounds
    records = {}
    for element in elements[:MAX_RESULTS]:
        record = normalize_element(element)
        if record is None:
            continue
        point = record["coordinates"]
        lat, lon = point["latitude"], point["longitude"]
        # A way/relation intersecting the query area can have its center outside.
        if south <= lat <= north and west <= lon <= east and (polygon is None or contains(polygon, lat, lon)):
            records.setdefault(record["provider_ids"]["osm"], record)
    return list(records.values()), truncated
