"""OpenStreetMap discovery; independent of route calculation."""
import logging
import math
import re
from uuid import uuid4

import requests
from opening_hours import opening_hours_to_time_windows
from datetime import date

ALIASES = {
    "bakery": ("bakery", "bäckerei", "boulangerie", "panetteria"),
    "farm": ("farm shop", "hofladen", "vente à la ferme", "spaccio agricolo"),
    "butcher": ("butcher", "metzgerei", "boucherie", "macelleria"),
    "cheese": ("cheese", "cheese shop", "käserei", "fromagerie", "formaggeria"),
    "supermarket": ("supermarket", "supermarkt", "supermarché", "supermercato"),
}
ENDPOINT = "https://overpass-api.de/api/interpreter"
logger = logging.getLogger(__name__)


def normalize_query(query):
    return " ".join(query.casefold().split())


def build_query(query, bounds, polygon=None):
    query = normalize_query(query)
    if not query or len(query) > 120:
        raise ValueError("Enter a search term of at most 120 characters")
    if len(bounds) != 4 or not all(math.isfinite(v) for v in bounds):
        raise ValueError("Invalid search bounds")
    south, west, north, east = bounds
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("Invalid search bounds")
    if north - south > 1 or east - west > 1:
        raise ValueError("Search area too large; zoom in or draw a smaller area")
    area = ",".join(f"{v:.7f}" for v in bounds)
    if polygon is not None:
        if not 3 <= len(polygon) <= 1000 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) or not (south <= p[0] <= north and west <= p[1] <= east) for p in polygon):
            raise ValueError("Invalid search polygon")
        area = 'poly:"' + " ".join(f"{lat:.7f} {lon:.7f}" for lat, lon in polygon) + '"'
    # Escape both the regex and the Overpass quoted string.
    pattern = re.escape(query).replace("\\", "\\\\").replace('"', '\\"')
    clauses = [f'nwr["{key}"~"{pattern}",i]({area});' for key in ("name", "brand", "operator")]
    for category, aliases in ALIASES.items():
        if query in aliases:
            clauses.append(f'nwr["shop"="{category}"]({area});')
    return "[out:json][timeout:20];(" + "".join(clauses) + ");out center 501;"


def parse_hours(value):
    """Convert only unambiguous weekly schedules; reject unsupported rules entirely."""
    days = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    if value == "24/7":
        return [{"days": list(names), "times": ["00:00-24:00"]}]
    schedule = [[] for _ in days]
    used = set()
    for rule in value.split(";"):
        match = re.fullmatch(r"\s*((?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?(?:,(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?)*)\s+([0-9:, -]+)\s*", rule)
        if not match:
            return None
        selected = set()
        for span in match[1].split(","):
            ends = span.split("-")
            first, last = days.index(ends[0]), days.index(ends[-1])
            selected.update((first + i) % 7 for i in range((last-first)%7+1))
        if selected & used:
            return None
        used.update(selected)
        for interval in match[2].split(","):
            m = re.fullmatch(r"\s*(\d{2}):(\d{2})-(\d{2}):(\d{2})\s*", interval)
            if not m:
                return None
            h, minute, end_h, end_m = map(int, m.groups())
            if h > 23 or minute > 59 or end_h > 24 or end_m > 59 or (end_h == 24 and end_m):
                return None
            start, end = h*60+minute, end_h*60+end_m
            if start == end:
                return None
            for day in selected:
                schedule[day].append(f"{h:02}:{minute:02}-{end_h:02}:{end_m:02}" if end > start else f"{h:02}:{minute:02}-24:00")
                if end < start and end:
                    schedule[(day+1)%7].append(f"00:00-{end_h:02}:{end_m:02}")
    result = [{"days": [names[i]], "times": sorted(times)} for i, times in enumerate(schedule) if times]
    try:
        opening_hours_to_time_windows(result, date(2026, 1, 1))
    except ValueError:
        return None
    return result or None


def normalize_element(element):
    if not isinstance(element, dict):
        return None
    tags = element.get("tags", {})
    if not isinstance(tags, dict) or any(not isinstance(v, str) for v in tags.values()):
        return None
    name = tags.get("name") or tags.get("brand") or tags.get("operator")
    if not name or not name.strip():
        return None
    kind, key = element.get("type"), element.get("id")
    if kind not in ("node", "way", "relation") or not isinstance(key, int):
        return None
    point = element if kind == "node" else element.get("center", {})
    if not isinstance(point, dict):
        return None
    lat, lon = point.get("lat"), point.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    street = " ".join(tags.get(k, "") for k in ("addr:street", "addr:housenumber")).strip()
    city = " ".join(tags.get(k, "") for k in ("addr:postcode", "addr:city")).strip()
    location = ", ".join(part for part in (street, city) if part) if tags.get("addr:street") and tags.get("addr:housenumber") and tags.get("addr:city") else f"{lon},{lat}"
    record = {
        "id": str(uuid4()), "name": name, "location": location, "draft": True,
        "coordinates": {"latitude": lat, "longitude": lon, "location": location, "source": "OpenStreetMap"},
        "provider_ids": {"osm": f"{kind}/{key}"},
        "provenance": {"source": "OpenStreetMap", "osm_tags": tags},
    }
    website = tags.get("website") or tags.get("contact:website")
    if website:
        record["website"] = website
    if tags.get("opening_hours"):
        record["notes"] = "OSM opening hours (unverified): " + tags["opening_hours"]
    hours = parse_hours(tags.get("opening_hours", ""))
    if hours:
        record["opening_hours"] = hours
        record["draft"] = False
    if tags.get("shop"):
        record["tags"] = [tags["shop"]]
    return record


def discover(query, bounds, polygon=None):
    overpass_query = build_query(query, bounds, polygon)
    logger.debug("Overpass query: %s", overpass_query)
    response = requests.post(ENDPOINT, data={"data": overpass_query}, timeout=(5, 30))
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get("remark"):
        logger.warning("Overpass remark: %s", str(payload["remark"])[:2000])
        raise RuntimeError("Overpass: " + str(payload["remark"])[:500])
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        logger.warning("Unexpected Overpass response: status=%s content_type=%s body=%r", response.status_code, response.headers.get("Content-Type"), response.text[:2000])
        raise RuntimeError("Invalid Overpass response; see backend logs for response body")
    elements = payload["elements"]
    if len(elements) > 500:
        raise ValueError("Too many results; narrow the search area")
    records = []
    for element in elements:
        record = normalize_element(element)
        if record is not None:
            point = record["coordinates"]
            if polygon is None or contains(polygon, point["latitude"], point["longitude"]):
                records.append(record)
    return records


def contains(polygon, lat, lon):
    inside = False
    for i, (a, b) in enumerate(polygon):
        c, d = polygon[i-1]
        cross = (lat-a)*(d-b)-(lon-b)*(c-a)
        if abs(cross) < 1e-12 and min(a,c) <= lat <= max(a,c) and min(b,d) <= lon <= max(b,d):
            return True
        if (a > lat) != (c > lat) and lon < (d-b)*(lat-a)/(c-a)+b:
            inside = not inside
    return inside
