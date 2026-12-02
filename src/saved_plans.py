import json
import sqlite3
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from destinations import normalize_metadata
from planning import _endpoint_window, _duration
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import datetime
from opening_hours import opening_hours_to_time_windows


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Endpoint(StrictModel):
    id: str | None = None
    name: str | None = None
    location: str
    time_window: list[str] = Field(min_length=2, max_length=2)
    service_minutes: int | float = 0


class Visit(StrictModel):
    destination_id: str
    service_minutes: int | float = 0
    opening_hours: list[dict] | None = None
    required: bool = True
    priority: int | None = None


class Plan(StrictModel):
    timezone: str
    same_start_location: bool = False
    start: Endpoint
    end: Endpoint
    stops: list[Visit]


def validate_plan(plan):
    try:
        plan = Plan.model_validate(normalize_metadata(plan)).model_dump(exclude_none=True, exclude_unset=True)
        zone = ZoneInfo(plan["timezone"])
    except (ValidationError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Invalid route definition: " + str(exc)) from exc
    if not plan["start"]["location"].strip() or (not plan.get("same_start_location") and not plan["end"]["location"].strip()):
        raise ValueError("Endpoint location is required")
    low, high = _endpoint_window(plan["start"], zone)
    end_low, end_high = _endpoint_window(plan["end"], zone)
    if not low <= high <= end_high or not low <= end_low <= end_high:
        raise ValueError("Invalid start/end planning windows")
    day = datetime.fromtimestamp(low, zone).date()
    if datetime.fromtimestamp(end_high, zone).date() != day or end_high - low > 86400:
        raise ValueError("Only single-day plans are supported")
    for node in [plan["start"], plan["end"], *plan["stops"]]:
        _duration(node)
    for visit in plan["stops"]:
        if "priority" in visit and (visit.get("required", True) or not 1 <= visit["priority"] <= 5):
            raise ValueError("Priority must be 1–5 and applies only to optional visits")
        if "opening_hours" in visit:
            opening_hours_to_time_windows(visit["opening_hours"], day)
    return plan


def insert_plan(db, key, name, plan, replace=False):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Plan name is required")
    plan = validate_plan(plan)
    visits = plan.pop("stops")
    for visit in visits:
        if db.execute("SELECT 1 FROM destinations WHERE id=?", (visit["destination_id"],)).fetchone() is None:
            raise ValueError("Unknown destination: " + visit["destination_id"])
    try:
        db.execute("INSERT INTO route_plans VALUES (?, ?, ?, ?)" +
                   (" ON CONFLICT(id) DO UPDATE SET name=excluded.name, name_key=excluded.name_key, definition=excluded.definition" if replace else ""),
                   (key, name.strip(), name.strip().casefold(), json.dumps({**plan, "stops": visits}, allow_nan=False)))
        db.execute("DELETE FROM route_visits WHERE plan_id=?", (key,))
        db.executemany("INSERT INTO route_visits VALUES (?, ?, ?)",
                       [(key, i, v["destination_id"]) for i, v in enumerate(visits)])
    except sqlite3.IntegrityError as exc:
        raise ValueError("Plan name already exists") from exc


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
