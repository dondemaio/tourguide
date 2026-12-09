from copy import deepcopy
from pathlib import Path
from typing import Protocol
from threading import RLock
import os
import re
import tempfile

import yaml

from planning import PlanValidationError
from opening_hours import opening_hours_to_time_windows
from datetime import date, datetime
import math


def normalize_metadata(value):
    """Normalize YAML-native dates and validate JSON-compatible metadata."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    if isinstance(value, list):
        return [normalize_metadata(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: normalize_metadata(item) for key, item in value.items()}
    raise ValueError("Provenance must contain JSON-compatible values")


def validate_coordinates(value, location):
    if not isinstance(value, dict) or not {"latitude", "longitude", "location", "source"} <= set(value) or set(value) - {"latitude", "longitude", "location", "source", "matched_address"}:
        raise ValueError("Coordinates require latitude, longitude, location and source")
    if "matched_address" in value and (not isinstance(value["matched_address"], str) or not value["matched_address"].strip()):
        raise ValueError("Invalid matched address")
    if not location or value["location"] != location:
        raise ValueError("Coordinates must match the destination location")
    for key, limit in (("latitude", 90), ("longitude", 180)):
        number = value[key]
        if type(number) not in (int, float) or not -limit <= number <= limit:
            raise ValueError(f"Invalid coordinate {key}")
    if not isinstance(value["source"], str) or not value["source"].strip():
        raise ValueError("Coordinates require a source")


def replacement_record(previous, record):
    if not isinstance(record, dict):
        raise ValueError("Destination must be a mapping")
    record = deepcopy(record)
    if "coordinates" not in record and previous.get("location") == record.get("location"):
        if "coordinates" in previous:
            record["coordinates"] = previous["coordinates"]
    elif record.get("coordinates") is None:
        record.pop("coordinates", None)
    elif previous.get("location") != record.get("location") and record.get("coordinates") == previous.get("coordinates"):
        record.pop("coordinates", None)
    return validate_destination(record)


def validate_destination(record):
    if not isinstance(record, dict):
        raise ValueError("Destination must be a mapping")
    for key in ("id", "name"):
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"Destination requires a nonempty {key}")
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", record["id"]):
        raise ValueError("Destination ID must be URL-safe (letters, digits, underscores, hyphens and non-leading dots)")
    for key in ("location", "website"):
        if key in record and (not isinstance(record[key], str) or not record[key].strip()):
            raise ValueError(f"Invalid destination {key}")
    if "opening_hours" in record:
        opening_hours_to_time_windows(record["opening_hours"], date(2026, 1, 1))
    if set(record) - {"id", "name", "location", "website", "opening_hours", "provider_ids", "tags", "provenance", "draft", "notes", "default_service_minutes", "coordinates"}:
        raise ValueError("Unknown destination fields")
    if "provider_ids" in record and (not isinstance(record["provider_ids"], dict)
            or any(not isinstance(k, str) or not isinstance(v, str)
                   for k, v in record["provider_ids"].items())):
        raise ValueError("provider_ids must map strings to strings")
    if "tags" in record and (not isinstance(record["tags"], list)
            or any(not isinstance(tag, str) for tag in record["tags"])):
        raise ValueError("tags must be a list of strings")
    if "provenance" in record:
        provenance = record["provenance"]
        if not isinstance(provenance, dict):
            raise ValueError("provenance must be a mapping")
        candidate = provenance.get("candidate", {})
        if not isinstance(candidate, dict) or any(not isinstance(v, str) for v in candidate.values()):
            raise ValueError("candidate provenance must contain string values")
    if type(record.get("draft", False)) is not bool:
        raise ValueError("draft must be a boolean")
    if "notes" in record and not isinstance(record["notes"], str):
        raise ValueError("notes must be a string")
    if "default_service_minutes" in record:
        minutes = record["default_service_minutes"]
        if type(minutes) not in (int, float) or not 0 <= minutes <= 1440:
            raise ValueError("Default visit duration must be between 0 and 1440 minutes")
    if "coordinates" in record:
        validate_coordinates(record["coordinates"], record.get("location"))
    normalized = deepcopy(record)
    if "provenance" in normalized:
        try:
            normalized["provenance"] = normalize_metadata(normalized["provenance"])
        except RecursionError as exc:
            raise ValueError("Provenance must not contain recursive values") from exc
    for rule in normalized.get("opening_hours", []):
        for key in ("date", "end_date"):
            if key in rule:
                rule[key] = date.fromisoformat(str(rule[key])).isoformat()
    return normalized


def validate_completeness(record):
    if not record.get("draft", False):
        if not record.get("location"):
            raise ValueError("A location is required for regular destinations")
        if not any(rule["times"] for rule in record.get("opening_hours", [])):
            raise ValueError("At least one opening interval is required for regular destinations")



def destination_name_key(name):
    return name.strip().casefold()


def duplicate_matches(record, records):
    """Shared identity and possible-duplicate checks; co-location alone is not identity."""
    def key(value):
        return " ".join((value or "").casefold().split())
    matches = []
    for other in records:
        if other["id"] == record.get("id"):
            continue
        reasons = []
        if key(record.get("name")) and key(record.get("name")) == key(other.get("name")):
            reasons.append("name")
        if key(record.get("location")) and key(record.get("location")) == key(other.get("location")):
            reasons.append("location")
        if any(value and other.get("provider_ids", {}).get(provider) == value
               for provider, value in record.get("provider_ids", {}).items()):
            reasons.append("provider ID")
        if reasons:
            matches.append({"id": other["id"], "name": other["name"], "location": other.get("location"), "reasons": reasons})
    return matches


def require_unique_name(record, records):
    if any(existing["id"] != record["id"]
           and destination_name_key(existing["name"]) == destination_name_key(record["name"])
           for existing in records):
        raise ValueError(f"A destination with this name already exists: {record['name']}")


class DestinationRepository(Protocol):
    def list(self) -> list[dict]: ...
    def get(self, destination_id: str) -> dict: ...
    def add(self, record: dict) -> None: ...
    def replace(self, destination_id: str, record: dict) -> None: ...
    def delete(self, destination_id: str) -> None: ...
    def store_coordinates(self, destination_id: str, coordinates: dict, expected=None) -> bool: ...


class YamlDestinationRepository:
    """Serialize read-modify-write operations within a repository instance."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = RLock()

    def list(self):
        if not self.path.exists():
            return []
        records = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError("Destination repository must contain a list")
        records = [validate_destination(record) for record in records]
        if len({record["id"] for record in records}) != len(records):
            raise ValueError("Duplicate destination IDs")
        return records

    def get(self, destination_id):
        for record in self.list():
            if record["id"] == destination_id:
                return record
        raise ValueError(f"Unknown destination: {destination_id}")

    def add(self, record):
        with self._lock:
            record = validate_destination(record)
            validate_completeness(record)
            records = self.list()
            if any(existing["id"] == record["id"] for existing in records):
                raise ValueError(f"Destination already exists: {record['id']}")
            require_unique_name(record, records)
            records.append(record)
            self._write(records)

    def replace(self, destination_id, record):
        with self._lock:
            record = replacement_record(self.get(destination_id), record)
            validate_completeness(record)
            if record["id"] != destination_id:
                raise ValueError("Destination ID cannot change")
            records = self.list()
            for index, existing in enumerate(records):
                if existing["id"] == destination_id:
                    require_unique_name(record, records)
                    records[index] = record
                    self._write(records)
                    return
            raise ValueError(f"Unknown destination: {destination_id}")

    def store_coordinates(self, destination_id, coordinates, expected=None):
        with self._lock:
            records = self.list()
            for record in records:
                if record["id"] == destination_id and record.get("location") == coordinates["location"] and record.get("coordinates") == expected:
                    validate_coordinates(coordinates, record["location"])
                    record["coordinates"] = coordinates
                    self._write(records)
                    return True
            return False

    def delete(self, destination_id):
        with self._lock:
            records = self.list()
            remaining = [record for record in records if record["id"] != destination_id]
            if len(remaining) == len(records):
                raise ValueError(f"Unknown destination: {destination_id}")
            self._write(remaining)

    def _write(self, records):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                yaml.safe_dump(records, stream, allow_unicode=True, sort_keys=False)
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def resolve_plan(plan, repository: DestinationRepository):
    if not isinstance(plan, dict) or not isinstance(plan.get("stops"), list):
        raise ValueError("Plan requires a stops list")
    resolved = deepcopy(plan)
    if resolved.pop("same_start_location", False):
        resolved["end"]["location"] = resolved["start"]["location"]
        resolved["end"].pop("name", None)
        if "name" in resolved["start"]:
            resolved["end"]["name"] = resolved["start"]["name"]
    stops = []
    records = {record["id"]: record for record in repository.list()}
    for i, visit in enumerate(resolved["stops"]):
        def invalid(message):
            raise PlanValidationError([{"field": f"stops.{i}", "code": "INVALID_DESTINATION", "message": message, "severity": "error"}])
        if not isinstance(visit, dict) or not isinstance(visit.get("destination_id"), str):
            invalid("Visit requires a destination_id")
        key = visit["destination_id"]
        if key not in records:
            invalid(f"Unknown destination: {key}")
        destination = deepcopy(records[key])
        if destination.get("draft", False):
            invalid(f"Draft destination cannot be planned: {destination['name']}")
        if not destination.get("location"):
            invalid(f"Destination {destination['name']} has no location")
        if set(visit) - {"destination_id", "service_minutes", "opening_hours", "required", "priority"}:
            invalid("Unknown visit fields")
        destination.setdefault("opening_hours", [])
        destination.update({key: value for key, value in visit.items() if key != "destination_id"})
        stops.append(destination)
    resolved["stops"] = stops
    return resolved
