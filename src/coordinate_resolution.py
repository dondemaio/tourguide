from provider_cache import geocode_locations


def parse_coordinates(value):
    try:
        lon, lat = map(float, value.split(","))
        if -180 <= lon <= 180 and -90 <= lat <= 90:
            return lon, lat
    except (ValueError, AttributeError):
        pass
    return None


def resolve_locations(nodes, repository, geocoder, config, cache):
    """Reuse address-bound coordinates; resolve only missing locations."""
    results = [None] * len(nodes)
    missing = {}
    for index, node in enumerate(nodes):
        location = node["location"]
        coordinates = node.get("coordinates")
        if coordinates and coordinates["location"] == location:
            results[index] = f'{coordinates["longitude"]},{coordinates["latitude"]}'
        elif parse_coordinates(location) is not None:
            results[index] = location
        else:
            missing.setdefault(location, []).append(index)

    if missing:
        values = geocode_locations(geocoder, list(missing), config, cache)
        if len(values) != len(missing) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError("Geocoder returned invalid locations")
        for indices, value in zip(missing.values(), values):
            for index in indices:
                results[index] = value

    for index, node in enumerate(nodes):
        if "visit_index" not in node or "coordinates" in node:
            continue
        point = parse_coordinates(results[index])
        if point is None:
            continue
        lon, lat = point
        source = "location" if parse_coordinates(node["location"]) is not None else config.get("geocoder", {}).get("backend", "geocoder")
        repository.store_coordinates(node["id"], {
            "longitude": lon, "latitude": lat, "location": node["location"], "source": source
        })
    return results
