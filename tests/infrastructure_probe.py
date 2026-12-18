"""Exercise the real services through the application network; no provider mocks."""
import math
import socket
import sys
import requests


def get(url, **kwargs):
    result = requests.get(url, timeout=45, **kwargs)
    result.raise_for_status()
    return result


def post(path, payload):
    result = requests.post("http://localhost:8000" + path, json=payload, timeout=90)
    assert result.ok, (path, result.status_code, result.text)
    return result.json()


app = "http://localhost:8000"
assert get(app + "/api/health").json() == {"status": "ok"}
assert get(app + "/api/destinations/existing").json()["name"] == "Existing destination"
assert get(app + "/api/map-config").json()["tile_url"] == "/tiles/{z}/{x}/{y}.png"
for path in ("/", "/destinations", "/static/vendor/leaflet/leaflet.js",
             "/static/vendor/leaflet/leaflet.css",
             "/static/vendor/markercluster/leaflet.markercluster.js",
             "/static/vendor/leaflet/images/marker-icon.png", "/docs", "/redoc", "/openapi.json",
             "/static/vendor/swagger/swagger-ui-bundle.js", "/static/vendor/swagger/swagger-ui.css",
             "/static/vendor/redoc/redoc.standalone.js"):
    assert get(app + path).content, path
z = 15
lon, lat = 7.425, 43.738
x = int((lon + 180) / 360 * 2**z)
y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**z)
tile = get(f"{app}/tiles/{z}/{x}/{y}.png")
assert tile.content.startswith(b"\x89PNG\r\n\x1a\n")
point = post("/api/destinations/preview-coordinates", {"location": "Monte Carlo, Monaco"})
assert point["source"] == "nominatim", point
assert 7 < point["longitude"] < 8 and 43 < point["latitude"] < 44, point
plan = {
    "timezone": "Europe/Monaco", "date": "2026-12-14",
    "start": {"location": "7.420,43.732", "departure_time": "09:00"},
    "end": {"location": "7.429,43.742", "latest_arrival_time": "18:00"},
    "stops": [{"destination_id": "existing", "service_minutes": 5}],
}
route = post("/api/routes", plan)
assert route["route"]["status"] == "feasible", route
assert route["geometry"], route
query = "[out:json][timeout:20];node(43.72,7.40,43.76,7.45)[amenity];out 1;"
overpass = get("http://overpass/api/interpreter", params={"data": query}).json()
assert overpass["elements"], overpass
discoveries = post("/api/discovery/search", {"query":"casino","bounds":[43.72,7.40,43.76,7.45]})
assert discoveries, "No discovery results from the local OSM extract"
# Cover a country-scale viewport and the exact floating-point extrema
# scenario from the lasso review finding using the actual local provider.
wide_bounds = [41.00000004, 3.00000004, 49.00000001, 13.00000001]
south, west, north, east = wide_bounds
wide_polygon = [[south, west], [north, west], [north, east], [south, east]]
wide = post("/api/discovery/search", {"query":"casino","bounds":wide_bounds,"polygon":wide_polygon})
assert {candidate["record"]["provider_ids"]["osm"] for candidate in discoveries if candidate["record"]} <= {
    candidate["record"]["provider_ids"]["osm"] for candidate in wide if candidate["record"]}, wide
assert all(candidate["record"]["provider_ids"]["osm"] and candidate["review_signature"]
           for candidate in discoveries if candidate["record"]), discoveries
if "--offline" not in sys.argv:
    candidate = next(candidate for candidate in discoveries if candidate["status"] == "new")
    result = post("/api/discovery/import", {"candidates":[candidate]})[0]
    assert result["status"] == "added" and result["record"]["draft"], result
else:
    saved = get(app + "/api/destinations").json()
    saved_osm = {record.get("provider_ids", {}).get("osm") for record in saved}
    assert any(candidate["record"] and candidate["record"]["provider_ids"]["osm"] in saved_osm
               and candidate["status"] != "new" for candidate in discoveries), discoveries
if "--offline" in sys.argv:
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=3):
            raise AssertionError("External connectivity unexpectedly available")
    except OSError:
        pass
print("Local map, catalog, geocoding, routing, Overpass and discovery verified")
