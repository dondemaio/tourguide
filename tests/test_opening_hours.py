from datetime import date
import pytest
from opening_hours import opening_hours_to_time_windows


def test_split_hours_and_aliases():
    hours = [{"days": [" MONDAY ", "Tue"], "times": ["08:30-12:00", "13:30-17:30"]},
             {"days": ["Fri"], "times": ["09:00-10:00"]}]
    assert opening_hours_to_time_windows(hours, date(2026, 11, 23)) == [
        ["2026-11-23T08:30", "2026-11-23T12:00"],
        ["2026-11-23T13:30", "2026-11-23T17:30"],
    ]


def test_closed_day():
    assert opening_hours_to_time_windows(
        [{"days": ["Mon"], "times": ["09:00-10:00"]}], date(2026, 11, 24)
    ) == []


@pytest.mark.parametrize("interval", ["09:00", "10:00-09:00", "09:00-09:00", "25:00-26:00"])
def test_invalid_range(interval):
    with pytest.raises(ValueError):
        opening_hours_to_time_windows(
            [{"days": ["Mon"], "times": [interval]}], date(2026, 11, 23)
        )


def test_unknown_day():
    with pytest.raises(ValueError, match="Unknown opening-hours day"):
        opening_hours_to_time_windows(
            [{"days": ["Funday"], "times": ["09:00-10:00"]}], date(2026, 11, 23)
        )


def test_midnight_and_full_day():
    assert opening_hours_to_time_windows(
        [{"days": ["Mon"], "times": ["00:00-24:00"]}], date(2026, 11, 23)
    ) == [["2026-11-23T00:00", "2026-11-24T00:00"]]


def test_exception_precedence():
    hours = [{"days": ["Mon"], "times": ["08:00-18:00"]},
             {"days": ["Mon"], "week_of_month": 1, "times": ["10:00-12:00"]},
             {"date": "2026-12-07", "times": []}]
    assert opening_hours_to_time_windows(hours, date(2026, 12, 7)) == []
    assert opening_hours_to_time_windows(hours, date(2027, 1, 4)) == [
        ["2027-01-04T10:00", "2027-01-04T12:00"]]
    assert opening_hours_to_time_windows(hours, date(2026, 12, 14)) == [
        ["2026-12-14T08:00", "2026-12-14T18:00"]]


@pytest.mark.parametrize("times", [
    ["08:00-12:00", "11:00-13:00"],
    ["08:00-12:00", "08:00-12:00"],
    ["24:00-24:00"], ["23:00-24:01"], ["18:00-02:00"],
])
def test_invalid_intervals_even_on_other_weekday(times):
    with pytest.raises(ValueError):
        opening_hours_to_time_windows([{"days": ["Tue"], "times": times}], date(2026, 11, 23))


def test_adjacent_intervals_and_order():
    assert opening_hours_to_time_windows(
        [{"days": ["Mon"], "times": ["12:00-18:00", "08:00-12:00"]}], date(2026, 11, 23)
    ) == [["2026-11-23T08:00", "2026-11-23T18:00"]]


def test_overlap_across_rules():
    with pytest.raises(ValueError, match="Overlapping"):
        opening_hours_to_time_windows([
            {"days": ["Mon"], "times": ["08:00-12:00"]},
            {"days": ["Monday"], "times": ["11:00-13:00"]},
        ], date(2026, 11, 23))


@pytest.mark.parametrize("day,closed", [(date(2026,12,23),False),(date(2026,12,24),True),(date(2027,1,3),True),(date(2027,1,4),False)])
def test_vacation_range(day, closed):
    hours = [{"days": ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"], "times": ["08:00-18:00"]},
             {"date":"2026-12-24","end_date":"2027-01-03","times":[]}]
    assert (opening_hours_to_time_windows(hours, day) == []) is closed


def test_range_replaces_hours_and_rejects_overlap():
    hours = [{"date":"2026-12-24","end_date":"2027-01-03","times":["10:00-12:00"]}]
    assert opening_hours_to_time_windows(hours,date(2027,1,1)) == [["2027-01-01T10:00","2027-01-01T12:00"]]
    with pytest.raises(ValueError,match="overlapping"):
        opening_hours_to_time_windows(hours+[{"date":"2027-01-03","times":[]}],date(2026,1,1))
    with pytest.raises(ValueError,match="precedes"):
        opening_hours_to_time_windows([{"date":"2027-01-03","end_date":"2027-01-01","times":[]}],date(2026,1,1))
