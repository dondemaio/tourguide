from copy import deepcopy
from pathlib import Path
from threading import RLock

import yaml

from destination_exchange import review_import, commit_import, export_destinations
from destinations import YamlDestinationRepository
from saved_plans import SavedPlans
from sqlite_destinations import SqliteDestinationRepository
from route_service import calculate_route, render_route
from coordinate_resolution import resolve_locations
from backends.factory import create_geocoder
from provider_cache import ProviderCache
from requests.exceptions import RequestException


class Application:
    """Single-process application boundary; serialize repository mutations."""

    def __init__(self, repository, config, plan_path):
        self.repository = repository
        self.config = config
        self.plan_path = Path(plan_path)
        self.plans = SavedPlans(repository) if isinstance(repository, SqliteDestinationRepository) else None
        self.lock = RLock()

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

    def add_destination(self, record):
        with self.lock:
            self.repository.add(record)

    def replace_destination(self, key, record):
        with self.lock:
            self.repository.replace(key, record)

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
