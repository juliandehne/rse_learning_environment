from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.models import Event
from app.services.summary import week_summary

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")
MONDAY = date(2026, 11, 30)
TUESDAY = date(2026, 12, 1)


def event(id: int, day: date, start: int, end: int) -> Event:
    return Event(
        id,
        f"Event {id}",
        datetime.combine(day, time(start), tzinfo=LONDON),
        datetime.combine(day, time(end), tzinfo=LONDON),
        "lecture",
        "local",
        "",
    )


def test_empty_week_has_seven_full_free_days_and_no_warnings() -> None:
    summary = week_summary([], TUESDAY)
    assert summary["week_start"] == "2026-11-30"
    assert summary["week_end"] == "2026-12-06"
    assert len(summary["free_slots"]) == 7
    assert summary["free_slots"][0] == {
        "start": "2026-11-30T08:00:00",
        "end": "2026-11-30T22:00:00",
        "minutes": 840,
    }
    assert summary["conflicts"] == []
    assert summary["overloaded_days"] == []


def test_events_split_free_slots() -> None:
    summary = week_summary([event(1, MONDAY, 10, 11)], MONDAY)
    assert summary["free_slots"][:2] == [
        {"start": "2026-11-30T08:00:00", "end": "2026-11-30T09:45:00", "minutes": 105},
        {"start": "2026-11-30T11:15:00", "end": "2026-11-30T22:00:00", "minutes": 645},
    ]


def test_conflicts_include_both_events() -> None:
    summary = week_summary(
        [event(1, TUESDAY, 9, 11), event(2, TUESDAY, 10, 12)], MONDAY
    )
    [conflict] = summary["conflicts"]
    assert (conflict["first"]["id"], conflict["second"]["id"]) == (1, 2)
    assert conflict["first"]["title"] == "Event 1"


def test_overloaded_day_reports_total_and_limit() -> None:
    summary = week_summary([event(1, TUESDAY, 8, 17)], MONDAY)
    assert summary["overloaded_days"] == [
        {"date": "2026-12-01", "minutes": 540, "limit_minutes": 480}
    ]
