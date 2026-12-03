import math
from copy import deepcopy
from datetime import datetime
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.parser import isoparse
from dateutil.tz import datetime_exists, datetime_ambiguous

from opening_hours import opening_hours_to_time_windows


def _timestamp(value, zone):
    if not isinstance(value, str):
        raise ValueError("Planning timestamps must be ISO strings")
    dt = isoparse(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=zone)
        if not datetime_exists(dt) or datetime_ambiguous(dt):
            raise ValueError(f"Ambiguous or nonexistent local time: {value}")
    if "T" not in value and "t" not in value and " " not in value:
        raise ValueError("Planning timestamps must include a time")
    if dt.microsecond:
        raise ValueError("Planning timestamps must use whole seconds")
    return int(dt.timestamp())


def _duration(node):
    minutes = node.get("service_minutes", 0)
    if type(minutes) not in (int, float) or not 0 <= minutes <= 1440:
        raise ValueError("service_minutes must be between 0 and 1440")
    return math.ceil(minutes * 60)


DEFAULT_PRIORITY = 3
PRIORITY_PENALTY_SECONDS = 1800


def priority_penalty(priority: int) -> int:
    """Priority 1 is highest; priority 5 is lowest."""
    return (6 - priority) * PRIORITY_PENALTY_SECONDS



@dataclass
class PreparedPlan:
    nodes: list
    windows: list
    services: list
    groups: list
    base_ts: int
    optional_groups: list
    omitted: list


def _endpoint_window(node, zone):
    window = node.get("time_window") if isinstance(node, dict) else None
    if not isinstance(window, (list, tuple)) or len(window) != 2:
        raise ValueError("Endpoint requires a two-bound time_window")
    return [_timestamp(value, zone) for value in window]


class PlanValidationError(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__("; ".join(issue["message"] for issue in issues))


def visit_issue(stop, index, code, message):
    return {"code": code, "field": f"stops.{index}", "message": message,
            "severity": "error" if stop.get("required", True) else "warning"}


def endpoint_windows(data):
    """Translate the public single-day definition into internal solver windows."""
    if "date" not in data:
        return data
    result = deepcopy(data)
    result["start"] = deepcopy(result["start"])
    result["end"] = deepcopy(result["end"])
    start = result["date"] + "T" + result["start"].pop("departure_time")
    end = result["date"] + "T" + result["end"].pop("latest_arrival_time")
    result["start"]["time_window"] = [start, start]
    result["end"]["time_window"] = [start, end]
    return result


def prepare_plan(data, issues=None):
    """Return nodes, relative service-start windows, durations, mandatory groups, epoch, optional groups and omissions."""
    data = endpoint_windows(data)
    try:
        zone = ZoneInfo(data["timezone"])
    except (KeyError, TypeError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Plan requires a valid IANA timezone") from exc
    start, end = data.get("start"), data.get("end")
    start_low, start_high = _endpoint_window(start, zone)
    end_low, end_high = _endpoint_window(end, zone)
    if not start_low <= start_high <= end_high or not start_low <= end_low <= end_high:
        raise ValueError("Invalid start/end planning windows")
    route_date = datetime.fromtimestamp(start_low, zone).date()
    if datetime.fromtimestamp(end_high, zone).date() != route_date or end_high - start_low > 86400:
        raise ValueError("Only single-day plans of up to 24 hours are supported")
    diagnostics = []
    nodes = [deepcopy(start)]
    windows = [(0, start_high - start_low)]
    services = [_duration(start)]
    groups = []
    optional_groups = []
    omitted = []
    for visit_index, stop in enumerate(data["stops"]):
        required = stop.get("required", True)
        priority = stop.get("priority", DEFAULT_PRIORITY)
        if type(required) is not bool:
            raise ValueError("required must be boolean")
        if type(priority) is not int or not 1 <= priority <= 5:
            raise ValueError("priority must be an integer from 1 to 5")
        if required and "priority" in stop:
            raise ValueError("priority applies only to optional visits")
        duration = _duration(stop)
        indices = []
        if "opening_hours" not in stop:
            raise ValueError(f"Stop {stop['id']} needs opening_hours")
        opening_windows = opening_hours_to_time_windows(stop["opening_hours"], route_date)
        absolute = [(_timestamp(low, zone), _timestamp(high, zone)) for low, high in opening_windows]
        for opening, closing in absolute:
            earliest = max(start_low, opening)
            latest = min(end_high - duration, closing - max(duration, 1))
            if earliest > latest:
                continue
            indices.append(len(nodes))
            nodes.append({**deepcopy(stop), "visit_index": visit_index})
            windows.append((earliest - start_low, latest - start_low))
            services.append(duration)
        if not indices:
            name = stop.get("name") or stop.get("id", "Visit")
            if not absolute:
                code, reason = "CLOSED", "is closed"
            elif not any(closing - opening >= max(duration, 1) for opening, closing in absolute):
                code, reason = "VISIT_TOO_LONG", "has no opening window long enough for the visit"
            else:
                code, reason = "OUTSIDE_PLAN_WINDOW", "has no opening window fitting the visit within the planning period"
            diagnostics.append(visit_issue(stop, visit_index, code, f"{name} {reason} on {route_date}"))
            if not required:
                omitted.append((visit_index, "no_fitting_opening_window"))
                continue
            continue
        if not required:
            optional_groups.append((indices, priority_penalty(priority)))
        elif len(indices) > 1:
            groups.append(indices)
    if issues is not None:
        issues.extend(diagnostics)
    elif any(issue["severity"] == "error" for issue in diagnostics):
        raise PlanValidationError(diagnostics)
    nodes.append(deepcopy(end))
    windows.append((end_low - start_low, end_high - start_low))
    services.append(_duration(end))
    return PreparedPlan(nodes, windows, services, groups, start_low, optional_groups, omitted)
