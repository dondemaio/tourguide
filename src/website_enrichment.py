"""Review-only destination proposals from bounded, explicit website retrieval."""
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
import re

from opening_hours import DAY_ALIASES, opening_hours_to_time_windows, parse_weekly_hours
from website_fetch import fetch_html


DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
OSM_DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
# Schema.org local-business types commonly used by shops, restaurants and
# visitor destinations. Unknown types are not guessed to be businesses.
BUSINESS_TYPES = {
    "localbusiness", "store", "grocerystore", "conveniencestore", "departmentstore",
    "wholesalestore", "foodestablishment", "bakery", "restaurant", "cafeorcoffeeshop",
    "barorpub", "fastfoodrestaurant", "icecreamshop", "winery", "brewery",
    "specialtystore", "florist", "gardenstore", "bookstore", "clothingstore",
    "jewelrystore", "shoestore", "sportinggoodsstore", "bicyclestore", "petstore",
    "hardwarestore", "electronicsstore", "furniturestore", "homegoodsstore",
    "healthandbeautybusiness", "pharmacy", "museum", "touristattraction",
    "lodgingbusiness", "hotel", "hostel", "bedandbreakfast", "farm",
}
MAX_SCRIPTS = 32
MAX_ENTITIES = 6000


class _JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.current = None
        self.truncated = False

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        script_type = (dict(attrs).get("type") or "").split(";", 1)[0].strip().lower()
        if script_type == "application/ld+json":
            if len(self.scripts) >= MAX_SCRIPTS:
                self.truncated = True
            else:
                self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            self.scripts.append("".join(self.current))
            self.current = None


def _text(value, limit=512):
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned or len(cleaned) > limit or any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in cleaned):
        return None
    return cleaned


def _key(value):
    return " ".join((value or "").casefold().split())


def _schema_name(value):
    if not isinstance(value, str):
        return ""
    return value.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1].casefold()


def _address(value):
    if not isinstance(value, dict):
        return None
    street = _text(value.get("streetAddress"))
    locality = _text(value.get("addressLocality"))
    if not street or not locality:
        return None
    postcode = _text(value.get("postalCode"))
    country = value.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name")
    country = _text(country)
    return ", ".join(filter(None, (street, " ".join(filter(None, (postcode, locality))), country)))


def _entities(html, name):
    parser = _JsonLdParser()
    parser.feed(html)
    parser.close()
    warnings = []
    if parser.truncated:
        return [], ["Too many JSON-LD blocks; no proposals generated"]
    stack = []
    for script in parser.scripts:
        try:
            stack.append(json.loads(script))
        except (ValueError, RecursionError):
            warnings.append("An invalid JSON-LD block was ignored")
    # Reverse the input order for a deterministic depth-first traversal.
    stack.reverse()
    found = {}
    visited = 0
    while stack:
        obj = stack.pop()
        visited += 1
        if visited > MAX_ENTITIES:
            return [], warnings + ["Structured metadata is too complex; no proposals generated"]
        if isinstance(obj, list):
            stack.extend(reversed(obj))
        elif isinstance(obj, dict):
            stack.extend(reversed(list(obj.values())))
            types = obj.get("@type", [])
            types = types if isinstance(types, list) else [types]
            types = {_schema_name(t) for t in types}
            entity_name = _text(obj.get("name"))
            fields = any(key in obj for key in ("address", "openingHours", "openingHoursSpecification"))
            if not entity_name or not fields:
                continue
            # A generic organization only qualifies when its name matches.
            if not (types & BUSINESS_TYPES or "organization" in types and _key(entity_name) == _key(name)):
                continue
            try:
                identity = json.dumps({
                    key: obj[key] for key in ("name", "address", "openingHours", "openingHoursSpecification", "specialOpeningHoursSpecification")
                    if key in obj
                }, sort_keys=True, ensure_ascii=False)
            except (ValueError, RecursionError):
                continue
            found.setdefault(identity, obj)
    return list(found.values()), list(dict.fromkeys(warnings))


def _time(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(\d{2}):(\d{2})(?::00)?", value.strip())
    if not match:
        return None
    hour, minute = map(int, match.groups())
    if hour > 24 or minute > 59 or hour == 24 and minute:
        return None
    return f"{hour:02}:{minute:02}"


def _specification(value):
    rows = value if isinstance(value, list) else [value]
    if not rows or len(rows) > 100:
        return None
    weekly = {}
    for row in rows:
        if not isinstance(row, dict) or any(k in row for k in ("validFrom", "validThrough")):
            return None
        days = row.get("dayOfWeek")
        days = days if isinstance(days, list) else [days]
        indices = {DAY_ALIASES.get(_schema_name(day)) for day in days}
        if not indices or None in indices:
            return None
        opens, closes = _time(row.get("opens")), _time(row.get("closes"))
        if not opens or not closes or opens == "24:00" or opens == closes:
            # Equal endpoints are ambiguous (closed vs open all day).
            return None
        for index in indices:
            interval = opens + "-" + closes
            if interval not in weekly.setdefault(index, []):
                weekly[index].append(interval)
    encoded = "; ".join(OSM_DAYS[index] + " " + ",".join(times) for index, times in sorted(weekly.items()))
    return parse_weekly_hours(encoded, include_closed=True)


def _legacy_hours(value):
    values = value if isinstance(value, list) else [value]
    if not values or len(values) > 100 or any(not isinstance(v, str) or len(v) > 2000 for v in values):
        return None
    return parse_weekly_hours("; ".join(values), include_closed=True)


def _weekly_map(rules):
    schedule = {}
    for rule in rules:
        if "date" in rule or "week_of_month" in rule:
            continue
        for day in rule["days"]:
            index = DAY_ALIASES[day.strip().lower()]
            schedule.setdefault(DAYS[index], []).extend(rule["times"])
    return {day: sorted(times) for day, times in schedule.items()}


def _hours(entity, warnings):
    schedules = []
    if "specialOpeningHoursSpecification" in entity:
        warnings.append("Special or holiday opening hours were not extracted; existing exceptions are preserved")
    for key, convert in (("openingHoursSpecification", _specification), ("openingHours", _legacy_hours)):
        if key not in entity:
            continue
        parsed = convert(entity[key])
        if parsed is None:
            warnings.append("Unsupported, ambiguous or invalid website opening hours; no hours proposed")
            return None, None
        schedules.append((_weekly_map(parsed), entity[key]))
    if not schedules:
        warnings.append("No supported opening hours found in the website metadata")
        return None, None
    if len(schedules) > 1 and schedules[0][0] != schedules[1][0]:
        warnings.append("Website opening-hours representations disagree; no hours proposed")
        return None, None
    return schedules[0]


def _evidence(value):
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True)
    # Evidence is display-only text and is bounded independently of the page.
    return raw if len(raw) <= 4000 else raw[:4000] + "…"


def extract_proposals(html, *, name, location, opening_hours, source_url, retrieved_at):
    """Compare supported metadata with the unsaved editor; never mutate it."""
    opening_hours_to_time_windows(opening_hours, date(2026, 1, 1))
    businesses, warnings = _entities(html, name)
    report = {"source_url": source_url, "retrieved_at": retrieved_at, "entity_name": None,
              "warnings": warnings, "proposals": []}
    if not businesses:
        warnings.append("No supported, named business metadata found on this page")
        return report
    matches = [obj for obj in businesses if _key(_text(obj.get("name"))) == _key(name)]
    if len(matches) == 1:
        entity = matches[0]
    elif len(matches) > 1 or len(businesses) > 1:
        # Do not combine fields from different locations or choose an arbitrary
        # branch. A known exact address can disambiguate same-named branches.
        candidates = matches or businesses
        address_matches = [obj for obj in candidates if location and _key(_address(obj.get("address"))) == _key(location)]
        if len(address_matches) != 1:
            warnings.append("Multiple business entities found; use the specific shop or branch website page")
            return report
        entity = address_matches[0]
    else:
        entity = businesses[0]
    report["entity_name"] = _text(entity.get("name"))
    if _key(report["entity_name"]) != _key(name):
        warnings.append("The website business name differs from the editor name; verify the business and branch before accepting")
    proposed_address = _address(entity.get("address"))
    if proposed_address:
        if _key(proposed_address) != _key(location):
            report["proposals"].append({"field": "location", "current": location or None,
                                        "proposed": proposed_address, "evidence": _evidence(entity["address"])})
    else:
        warnings.append("No complete street and locality address found in the metadata")
    schedule, raw_hours = _hours(entity, warnings)
    if schedule is not None:
        current = _weekly_map(opening_hours)
        for day in DAYS:
            if day in schedule and schedule[day] != current.get(day, []):
                report["proposals"].append({"field": "opening_hours", "day": day,
                                            "current": current.get(day, []), "proposed": schedule[day],
                                            "evidence": _evidence(raw_hours)})
        if len(schedule) < 7:
            warnings.append("Unspecified weekdays are left unchanged; missing hours do not mean closed")
    return report


def review_website(name, website, location, opening_hours):
    if not _text(name):
        raise ValueError("Enter a valid destination name before retrieving information")
    opening_hours_to_time_windows(opening_hours, date(2026, 1, 1))
    source_url, html = fetch_html(website)
    return extract_proposals(html, name=name, location=location, opening_hours=opening_hours,
                             source_url=source_url, retrieved_at=datetime.now(timezone.utc).isoformat())
