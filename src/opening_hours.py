import re
from datetime import date, datetime, time, timedelta


DAY_ALIASES = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}


def opening_hours_to_time_windows(opening_hours, route_date):
    """Expand structured recurring hours and date overrides into local windows."""
    if not isinstance(opening_hours, list):
        raise ValueError("Opening hours must be a list")
    recurring = []
    overrides = {}
    schedules = {}
    exceptions = []
    date_override = None
    for entry in opening_hours:
        if not isinstance(entry, dict) or "times" not in entry:
            raise ValueError("Opening-hours entries require times")
        if not isinstance(entry["times"], list):
            raise ValueError("Opening-hours times must be a list")
        intervals = [_parse_time_range(value) for value in entry["times"]]
        if "date" in entry:
            if set(entry) - {"date", "end_date", "times"}:
                raise ValueError("Date exceptions cannot contain recurring rules")
            day = date.fromisoformat(str(entry["date"]))
            end_day = date.fromisoformat(str(entry.get("end_date", entry["date"])))
            if end_day < day:
                raise ValueError("Opening-hours exception end date precedes start date")
            if any(day <= previous_end and previous_start <= end_day
                   for previous_start, previous_end in exceptions):
                raise ValueError("Duplicate or overlapping opening-hours date exceptions")
            exceptions.append((day, end_day))
            if day <= route_date <= end_day:
                date_override = intervals
        else:
            if set(entry) - {"days", "times", "week_of_month"} or not isinstance(entry.get("days"), list) or not entry["days"]:
                raise ValueError("Recurring opening hours require days and times")
            days = [_parse_day(day) for day in entry["days"]]
            week = entry.get("week_of_month")
            if "week_of_month" in entry and (type(week) is not int or not 1 <= week <= 5):
                raise ValueError("week_of_month must be an integer from 1 to 5")
            for day in days:
                key = (day, week)
                schedules.setdefault(key, []).extend(intervals)
                if day == route_date.weekday():
                    if week is None:
                        recurring.extend(intervals)
                    elif week == (route_date.day - 1) // 7 + 1:
                        overrides.setdefault(day, []).extend(intervals)
        _check_overlaps(intervals)
    for intervals in schedules.values():
        _check_overlaps(intervals)

    merged = []
    for start, end in sorted(date_override if date_override is not None else overrides.get(route_date.weekday(), recurring)):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return [[(datetime.combine(route_date, time()) + timedelta(minutes=start)).isoformat(timespec="minutes"),
             (datetime.combine(route_date, time()) + timedelta(minutes=end)).isoformat(timespec="minutes")]
            for start, end in merged]


def _parse_day(day):
    key = str(day).strip().lower()
    if key not in DAY_ALIASES:
        raise ValueError(f"Unknown opening-hours day: {day}")
    return DAY_ALIASES[key]


def _parse_time_range(value):
    parts = str(value).split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid opening-hours time range: {value}")
    start, end = _parse_time(parts[0]), _parse_time(parts[1], allow_midnight=True)
    if start >= end:
        raise ValueError(f"Opening-hours range must start before it ends: {value}")
    return start, end


def _parse_time(value, allow_midnight=False):
    if not re.fullmatch(r"\d{2}:\d{2}", value.strip()):
        raise ValueError(f"Invalid opening-hours time: {value}")
    hour, minute = map(int, value.strip().split(":"))
    if allow_midnight and hour == 24 and minute == 0:
        return 1440
    time(hour, minute)
    return hour * 60 + minute


def _check_overlaps(intervals):
    ordered = sorted(intervals)
    if any(left[1] > right[0] for left, right in zip(ordered, ordered[1:])):
        raise ValueError("Overlapping opening-hours intervals")


def parse_weekly_hours(value, include_closed=False):
    """Convert a conservative weekly subset; never guess unsupported OSM rules."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    days = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    if value == "24/7":
        return [{"days": list(names), "times": ["00:00-24:00"]}]
    day = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
    span = day + rf"(?:\s*-\s*{day})?"
    day_list = span + rf"(?:\s*,\s*{span})*"
    schedule = [[] for _ in days]
    used = set()
    explicitly_closed = set()
    for rule in value.split(";"):
        match = re.fullmatch(rf"\s*(?:({day_list})\s+)?(off|closed|[0-9:, -]+)\s*", rule)
        if not match:
            return None
        selected = set(range(7)) if match[1] is None else set()
        if match[1] is not None:
            for part in re.split(r"\s*,\s*", match[1]):
                ends = re.split(r"\s*-\s*", part)
                first, last = days.index(ends[0]), days.index(ends[-1])
                selected.update((first + i) % 7 for i in range((last-first) % 7 + 1))
        # Reject overriding rules instead of guessing rule precedence.
        if selected & used:
            return None
        used.update(selected)
        if match[2] in ("off", "closed"):
            explicitly_closed.update(selected)
            continue
        for interval in match[2].split(","):
            m = re.fullmatch(r"\s*(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2})\s*", interval)
            if not m:
                return None
            h, minute, end_h, end_m = map(int, m.groups())
            if h > 23 or minute > 59 or end_h > 24 or end_m > 59 or (end_h == 24 and end_m):
                return None
            start, end = h*60+minute, end_h*60+end_m
            if start == end:
                return None
            for index in selected:
                schedule[index].append(f"{h:02}:{minute:02}-{end_h:02}:{end_m:02}" if end > start else f"{h:02}:{minute:02}-24:00")
                if end < start and end:
                    schedule[(index+1) % 7].append(f"00:00-{end_h:02}:{end_m:02}")
    if any(schedule[index] for index in explicitly_closed):
        return None
    result = [{"days": [names[i]], "times": sorted(times)} for i, times in enumerate(schedule) if times or (include_closed and i in explicitly_closed)]
    try:
        # Shared validation checks every recurring weekday for overlap.
        opening_hours_to_time_windows(result, date(2026, 1, 1))
    except ValueError:
        return None
    return result or None

