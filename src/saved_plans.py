import json
import sqlite3
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from destinations import normalize_metadata
from planning import _endpoint_window, _duration, PlanValidationError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import datetime
from copy import deepcopy
from dateutil.parser import isoparse
from opening_hours import opening_hours_to_time_windows


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Endpoint(StrictModel):
    id: str | None = None
    name: str | None = None
    location: str
    service_minutes: int | float = 0


class StartEndpoint(Endpoint):
    departure_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class EndEndpoint(Endpoint):
    latest_arrival_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class Visit(StrictModel):
    destination_id: str
    service_minutes: int | float = 0
    opening_hours: list[dict] | None = None
    required: bool = True
    priority: int | None = None


class Plan(StrictModel):
    timezone: str
    same_start_location: bool = False
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start: StartEndpoint
    end: EndEndpoint
    stops: list[Visit]


def invalid_field(field, message):
    raise PlanValidationError([{"field": field, "code": "INVALID_INPUT",
                                "message": message, "severity": "error"}])


def migrate_legacy_plan(plan):
    plan = deepcopy(plan)
    zone = ZoneInfo(plan["timezone"])
    start = datetime.fromtimestamp(_endpoint_window(plan["start"], zone)[0], zone)
    end = datetime.fromtimestamp(_endpoint_window(plan["end"], zone)[1], zone)
    if start.date() != end.date():
        raise ValueError("Cannot migrate a multi-day plan")
    plan["date"] = start.date().isoformat()
    for role, key, value in (("start", "departure_time", start), ("end", "latest_arrival_time", end)):
        plan[role].pop("time_window")
        plan[role][key] = value.strftime("%H:%M")
    return validate_plan(plan)


def validate_plan(plan):
    try:
        plan = Plan.model_validate(normalize_metadata(plan)).model_dump(exclude_none=True, exclude_unset=True)
        zone = ZoneInfo(plan["timezone"])
    except ValidationError as exc:
        raise PlanValidationError([{"field": ".".join(map(str, e["loc"])), "code": "INVALID_INPUT", "message": e["msg"], "severity": "error"} for e in exc.errors()]) from exc
    except (ZoneInfoNotFoundError, ValueError) as exc:
        invalid_field("timezone", str(exc))
    for role in ("start", "end"):
        if not plan[role]["location"].strip() and not (role == "end" and plan.get("same_start_location")):
            invalid_field(role + ".location", "Endpoint location is required")
    from planning import endpoint_windows
    windows = endpoint_windows(plan)
    try:
        low, high = _endpoint_window(windows["start"], zone)
    except ValueError as exc:
        invalid_field("start.departure_time", str(exc))
    try:
        end_low, end_high = _endpoint_window(windows["end"], zone)
    except ValueError as exc:
        invalid_field("end.latest_arrival_time", str(exc))
    if not low <= high <= end_high or not low <= end_low <= end_high:
        invalid_field("end.latest_arrival_time", "Arrival deadline precedes departure")
    day = datetime.fromtimestamp(low, zone).date()
    if datetime.fromtimestamp(end_high, zone).date() != day or end_high - low > 86400:
        invalid_field("date", "Only single-day plans are supported")
    for field, node in [("start", plan["start"]), ("end", plan["end"]), *((f"stops.{i}", v) for i, v in enumerate(plan["stops"]))]:
        try:
            _duration(node)
        except ValueError as exc:
            invalid_field(field + ".service_minutes", str(exc))
    for i, visit in enumerate(plan["stops"]):
        if "priority" in visit and (visit.get("required", True) or not 1 <= visit["priority"] <= 5):
            invalid_field(f"stops.{i}.priority", "Priority must be 1–5 and applies only to optional visits")
        if "opening_hours" in visit:
            try:
                opening_hours_to_time_windows(visit["opening_hours"], day)
            except (ValueError, TypeError, KeyError) as exc:
                invalid_field(f"stops.{i}.opening_hours", str(exc))
    return plan


def insert_plan(db, key, name, plan, replace=False):
    if not isinstance(name, str) or not name.strip():
        invalid_field("name", "Plan name is required")
    plan = validate_plan(plan)
    visits = plan.pop("stops")
    for i, visit in enumerate(visits):
        if db.execute("SELECT 1 FROM destinations WHERE id=?", (visit["destination_id"],)).fetchone() is None:
            invalid_field(f"stops.{i}", "Unknown destination: " + visit["destination_id"])
    try:
        db.execute("INSERT INTO route_plans VALUES (?, ?, ?, ?)" +
                   (" ON CONFLICT(id) DO UPDATE SET name=excluded.name, name_key=excluded.name_key, definition=excluded.definition" if replace else ""),
                   (key, name.strip(), name.strip().casefold(), json.dumps({**plan, "stops": visits}, allow_nan=False)))
        db.execute("DELETE FROM route_visits WHERE plan_id=?", (key,))
        db.executemany("INSERT INTO route_visits VALUES (?, ?, ?)",
                       [(key, i, v["destination_id"]) for i, v in enumerate(visits)])
    except sqlite3.IntegrityError as exc:
        invalid_field("name", "Plan name already exists")


class SavedPlans:
    def __init__(self, repository):
        self.repository = repository

    def list(self):
        with self.repository._transaction() as db:
            return [{"id": r["id"], "name": r["name"], "plan": json.loads(r["definition"])}
                    for r in db.execute("SELECT * FROM route_plans ORDER BY rowid")]

    def save(self, name, plan, key=None):
        with self.repository._transaction(write=True) as db:
            if key is not None and not db.execute("SELECT 1 FROM route_plans WHERE id=?", (key,)).fetchone():
                raise ValueError("Unknown route plan")
            key = key or str(uuid4())
            insert_plan(db, key, name, plan, replace=True)
        return key

    def delete(self, key):
        with self.repository._transaction(write=True) as db:
            if not db.execute("DELETE FROM route_plans WHERE id=?", (key,)).rowcount:
                raise ValueError("Unknown route plan")
