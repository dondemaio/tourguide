"""OpenStreetMap discovery; independent of route calculation."""
import math
import re
from uuid import uuid4

import requests

ALIASES = {
    "bakery": ("bakery", "bäckerei", "boulangerie", "panetteria"),
    "farm": ("farm shop", "hofladen", "vente à la ferme", "spaccio agricolo"),
    "butcher": ("butcher", "metzgerei", "boucherie", "macelleria"),
    "cheese": ("cheese", "cheese shop", "käserei", "fromagerie", "formaggeria"),
    "supermarket": ("supermarket", "supermarkt", "supermarché", "supermercato"),
}
ENDPOINT = "https://overpass-api.de/api/interpreter"


def normalize_query(query):
    return " ".join(query.casefold().split())


def build_query(query, bounds):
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
    # Escape both the regex and the Overpass quoted string.
    pattern = re.escape(query).replace("\\", "\\\\").replace('"', '\\"')
    clauses = [f'nwr["{key}"~"{pattern}",i]({area});' for key in ("name", "brand", "operator")]
    for category, aliases in ALIASES.items():
        if query in aliases:
            clauses.append(f'nwr["shop"="{category}"]({area});')
    return "[out:json][timeout:20];(" + "".join(clauses) + ");out center 501;"


def normalize_element(element):
    tags = element.get("tags", {})
    name = tags.get("name") or tags.get("brand") or tags.get("operator")
    if not name or not name.strip():
        return None
    kind, key = element.get("type"), element.get("id")
    if kind not in ("node", "way", "relation") or not isinstance(key, int):
        return None
    point = element if kind == "node" else element.get("center", {})
    lat, lon = point.get("lat"), point.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    street = " ".join(tags.get(k, "") for k in ("addr:street", "addr:housenumber")).strip()
    city = " ".join(tags.get(k, "") for k in ("addr:postcode", "addr:city")).strip()
    location = ", ".join(part for part in (street, city) if part) or f"{lon},{lat}"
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
    return record


def discover(query, bounds):
    response = requests.post(ENDPOINT, data={"data": build_query(query, bounds)}, timeout=(5, 30))
    response.raise_for_status()
    payload = response.json()
    if payload.get("remark"):
        raise RuntimeError("Overpass returned an incomplete response")
    elements = payload["elements"]
    if len(elements) > 500:
        raise ValueError("Too many results; narrow the search area")
    records = []
    for element in elements:
        record = normalize_element(element)
        if record is not None:
            records.append(record)
    return records
