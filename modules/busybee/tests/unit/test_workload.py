from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.workload import daily_totals, find_overloaded_days

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")
DAY = date(2026, 12, 1)
NEXT_DAY = DAY + timedelta(days=1)


def at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=LONDON)


def hours(n: float) -> timedelta:
    return timedelta(hours=n)


def test_daily_totals_include_days_with_no_events() -> None:
    assert daily_totals([], DAY, NEXT_DAY) == {DAY: hours(0), NEXT_DAY: hours(0)}


def test_daily_totals_add_up_every_event_in_the_day() -> None:
    events = [(at(9), at(11)), (at(13), at(14, 30))]
    assert daily_totals(events, DAY, DAY) == {DAY: hours(3.5)}


def test_events_outside_planning_hours_still_count() -> None:
    events = [(at(6), at(7)), (at(22), at(23))]
    assert daily_totals(events, DAY, DAY) == {DAY: hours(2)}


def test_event_spanning_midnight_is_split_between_days() -> None:
    events = [(at(22), at(2, day=NEXT_DAY))]
    assert daily_totals(events, DAY, NEXT_DAY) == {DAY: hours(2), NEXT_DAY: hours(2)}


def test_events_outside_the_range_are_ignored() -> None:
    events = [(at(9, day=NEXT_DAY), at(18, day=NEXT_DAY))]
    assert daily_totals(events, DAY, DAY) == {DAY: hours(0)}


def test_overlapping_events_are_both_counted() -> None:
    # Double-booked time is scheduled twice; conflicts flag the overlap itself.
    events = [(at(9), at(14)), (at(12), at(17))]
    assert daily_totals(events, DAY, DAY) == {DAY: hours(10)}


def test_clock_change_day_counts_real_elapsed_time() -> None:
    spring = date(2026, 3, 29)  # clocks go forward at 01:00, so 00:00-03:00 is 2h
    events = [(at(0, day=spring), at(3, day=spring))]
    assert daily_totals(events, spring, spring) == {spring: hours(2)}


def test_utc_events_are_assigned_to_the_london_day() -> None:
    summer = date(2026, 7, 1)  # 23:30 UTC on 30 June is 00:30 on 1 July in London
    event = (
        datetime(2026, 6, 30, 23, 30, tzinfo=UTC),
        datetime(2026, 7, 1, 1, 30, tzinfo=UTC),
    )
    assert daily_totals([event], summer, summer) == {summer: hours(2)}


def test_exactly_the_daily_limit_is_not_overloaded() -> None:
    events = [(at(9), at(17))]
    assert find_overloaded_days(events, DAY, DAY) == []


def test_one_minute_over_the_limit_is_overloaded() -> None:
    events = [(at(9), at(17, 1))]
    assert find_overloaded_days(events, DAY, DAY) == [
        (DAY, hours(8) + timedelta(minutes=1))
    ]


def test_several_events_together_can_overload_a_day() -> None:
    events = [(at(8), at(12)), (at(13), at(16)), (at(18), at(20))]
    assert find_overloaded_days(events, DAY, DAY) == [(DAY, hours(9))]


def test_only_overloaded_days_are_returned_in_date_order() -> None:
    events = [
        (at(8, day=NEXT_DAY), at(18, day=NEXT_DAY)),
        (at(9), at(12)),
    ]
    assert find_overloaded_days(events, DAY, NEXT_DAY) == [(NEXT_DAY, hours(10))]


def test_custom_daily_limit_is_respected() -> None:
    events = [(at(9), at(13))]
    assert find_overloaded_days(events, DAY, DAY, daily_limit=hours(3)) == [
        (DAY, hours(4))
    ]


def test_naive_datetimes_are_rejected() -> None:
    naive = (datetime(2026, 12, 1, 9), datetime(2026, 12, 1, 10))
    with pytest.raises(ValueError, match="time zone"):
        daily_totals([naive], DAY, DAY)
