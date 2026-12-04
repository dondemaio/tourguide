from copy import deepcopy
from pathlib import Path
from threading import RLock, Lock

import yaml

from destination_exchange import review_import, commit_import, export_destinations
from destinations import YamlDestinationRepository, validate_coordinates
from saved_plans import SavedPlans
from sqlite_destinations import SqliteDestinationRepository
from route_service import calculate_route, render_route
from coordinate_resolution import resolve_locations, parse_coordinates
from backends.factory import create_geocoder
from provider_cache import ProviderCache, geocode_locations
from requests.exceptions import RequestException


class Application:
    """Single-process application boundary; serialize repository mutations."""

    def __init__(self, repository, config, plan_path):
        self.repository = repository
        self.config = config
        self.plan_path = Path(plan_path)
        self.plans = SavedPlans(repository) if isinstance(repository, SqliteDestinationRepository) else None
        self.lock = RLock()
        self.coordinate_maintenance_lock = Lock()

    @classmethod
    def from_files(cls, config_path, destinations_path, plan_path, database_path=None):
        with open(config_path, encoding="utf-8") as stream:
            config = yaml.safe_load(stream)
        database_path = database_path or Path(destinations_path).with_name('tourguide.db')
        repository = SqliteDestinationRepository(database_path, YamlDestinationRepository(destinations_path), plan_path)
        return cls(repository, config, plan_path)

    def default_plan(self):
        if self.plans is not None:
            plans = self.plans.list()
            if not plans:
                raise ValueError("No saved route plans")
            return plans[0]["plan"]
        with self.plan_path.open(encoding="utf-8") as stream:
            return yaml.safe_load(stream)

    def calculate(self, plan):
        result = calculate_route(plan, self.repository, self.config)
        rendering = render_route(result, self.config)
        geometry = None
        warning = None
        if self.config.get("cost_provider", {}).get("backend") == "osrm":
            if self.config.get("route_renderer", {}).get("backend") == "geojson":
                geometry = rendering
            else:
                config = deepcopy(self.config)
                config["route_renderer"] = {"backend": "geojson"}
                try:
                    geometry = render_route(result, config)
                except (RequestException, RuntimeError, ValueError):
                    warning = "Road geometry unavailable; itinerary remains valid."
        else:
            warning = "Road geometry is not available for this cost provider."
        return {"route": result, "rendering": rendering,
                "geometry": geometry, "geometry_warning": warning}

    def list_destinations(self):
        return self.repository.list()

    def get_destination(self, key):
        return self.repository.get(key)

    def resolve_destination_coordinates(self, key):
        with self.lock:
            record = self.repository.get(key)
            if not record.get("location"):
                raise ValueError("Destination has no location")
            settings = self.config.get("cache", {})
            cache = ProviderCache(settings.get("path", "cache/providers.sqlite3")) if settings.get("enabled", False) else None
            geocoder = create_geocoder(self.config.get("geocoder", {}))
            resolve_locations([{**record, "visit_index": 0}], self.repository, geocoder, self.config, cache)
            result = self.repository.get(key)
            if "coordinates" not in result:
                raise ValueError("Destination coordinates could not be resolved")
            return result

    def resolve_catalog_coordinates(self, mode="missing"):
        if mode not in ("missing", "refresh", "all"):
            raise ValueError("Invalid coordinate maintenance mode")
        if not self.coordinate_maintenance_lock.acquire(blocking=False):
            return None
        try:
            records = self.repository.list()
            report = {"mode": mode, "total": len(records), "resolved": 0,
                      "skipped": 0, "failed": 0, "failures": []}
            geocoder = create_geocoder(self.config.get("geocoder", {}))
            settings = self.config.get("cache", {})
            cache = ProviderCache(settings.get("path", "cache/providers.sqlite3")) if settings.get("enabled", False) else None
            resolved = {}
            for record in records:
                location = record.get("location")
                previous = record.get("coordinates")
                if not location or (previous and (mode == "missing" or
                        (mode == "refresh" and previous["source"] == "manual"))):
                    report["skipped"] += 1
                    continue
                try:
                    point = parse_coordinates(location)
                    source = "location"
                    if point is None:
                        source = self.config.get("geocoder", {}).get("backend", "geocoder")
                        # Explicit refresh must not reuse a cached provider result.
                        key = (location, previous is not None)
                        if key not in resolved:
                            values = geocode_locations(geocoder, [location], self.config,
                                                       None if previous else cache)
                            if len(values) != 1 or parse_coordinates(values[0]) is None:
                                raise ValueError("Invalid coordinates")
                            resolved[key] = parse_coordinates(values[0])
                        point = resolved[key]
                    lon, lat = point
                    with self.lock:
                        stored = self.repository.store_coordinates(record["id"], {
                            "longitude": lon, "latitude": lat, "location": location, "source": source
                        }, expected=previous)
                    if not stored:
                        report["skipped"] += 1
                    else:
                        report["resolved"] += 1
                except (RequestException, RuntimeError, ValueError, TypeError, KeyError) as exc:
                    report["failed"] += 1
                    report["failures"].append({"destination_id": record["id"],
                                               "name": record["name"], "location": location,
                                               "reason": "Coordinate resolution failed (" + type(exc).__name__ + ")"})
            return report
        finally:
            self.coordinate_maintenance_lock.release()

    def preview_coordinates(self, location):
        location = location.strip()
        if not location:
            raise ValueError("Location is required")
        point = parse_coordinates(location)
        matched = None
        source = "location"
        if point is None:
            geocoder = create_geocoder(self.config.get("geocoder", {}))
            if geocoder is None:
                raise ValueError("No geocoder configured")
            source = self.config["geocoder"]["backend"]
            try:
                value, matched = geocoder.resolve(location)
                point = parse_coordinates(value)
            except (RequestException, RuntimeError, ValueError, TypeError, KeyError, IndexError) as exc:
                raise ValueError("Location could not be resolved") from exc
        if point is None:
            raise ValueError("Location could not be resolved")
        lon, lat = point
        result = {"longitude": lon, "latitude": lat, "location": location, "source": source}
        if isinstance(matched, str) and matched.strip():
            result["matched_address"] = matched
        validate_coordinates(result, location)
        return result

    def _resolve_after_save(self, record):
        if record.get("location") and not record.get("coordinates"):
            try:
                coordinates = self.preview_coordinates(record["location"])
            except (ValueError, RequestException, RuntimeError):
                return
            with self.lock:
                self.repository.store_coordinates(record["id"], coordinates)

    def add_destination(self, record):
        with self.lock:
            self.repository.add(record)
            saved = self.repository.get(record["id"])
        self._resolve_after_save(saved)
        return self.repository.get(record["id"])

    def replace_destination(self, key, record):
        with self.lock:
            previous = self.repository.get(key)
            self.repository.replace(key, record)
            saved = self.repository.get(key)
        if previous.get("location") != saved.get("location"):
            self._resolve_after_save(saved)
        return self.repository.get(key)

    def delete_destination(self, key):
        with self.lock:
            self.repository.delete(key)

    def review(self, content, format):
        return review_import(content, format, self.repository)

    def commit(self, candidates, indices):
        with self.lock:
            return commit_import(candidates, indices, self.repository)

    def export(self, format, ids):
        return export_destinations(self.repository, format, ids)
