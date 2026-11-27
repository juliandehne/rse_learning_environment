from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.free_slots import find_free_slots

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")
DAY = date(2026, 12, 1)  # winter, so London == UTC; avoids DST noise


def at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=LONDON)


def slots_for(events: list[tuple[datetime, datetime]], **kwargs) -> list:
    return find_free_slots(events, DAY, DAY, **kwargs)


def test_empty_day_is_one_slot_covering_planning_hours() -> None:
    assert slots_for([]) == [(at(8), at(22))]


def test_single_event_removes_event_plus_buffer_either_side() -> None:
    events = [(at(10), at(11))]
    assert slots_for(events) == [(at(8), at(9, 45)), (at(11, 15), at(22))]


def test_back_to_back_events_leave_no_slot_between_them() -> None:
    events = [(at(10), at(11)), (at(11), at(12))]
    assert slots_for(events) == [(at(8), at(9, 45)), (at(12, 15), at(22))]


def test_overlapping_events_are_treated_as_one_block() -> None:
    events = [(at(10), at(12)), (at(11), at(13))]
    assert slots_for(events) == [(at(8), at(9, 45)), (at(13, 15), at(22))]


def test_unsorted_events_give_the_same_result() -> None:
    events = [(at(15), at(16)), (at(10), at(11))]
    assert slots_for(events) == [
        (at(8), at(9, 45)),
        (at(11, 15), at(14, 45)),
        (at(16, 15), at(22)),
    ]


def test_events_fully_outside_planning_hours_are_ignored() -> None:
    events = [(at(6), at(7)), (at(23), at(23, 30))]
    assert slots_for(events) == [(at(8), at(22))]


def test_buffer_of_event_just_before_planning_hours_still_applies() -> None:
    events = [(at(7), at(7, 50))]
    assert slots_for(events) == [(at(8, 5), at(22))]


def test_event_overlapping_start_of_planning_hours_is_clipped() -> None:
    events = [(at(7), at(9))]
    assert slots_for(events) == [(at(9, 15), at(22))]


def test_event_overlapping_end_of_planning_hours_is_clipped() -> None:
    events = [(at(21), at(23))]
    assert slots_for(events) == [(at(8), at(20, 45))]


def test_free_slot_of_exactly_30_minutes_is_kept() -> None:
    # 11:00 -> 12:00 is 60 min; minus 15 min buffer each side leaves exactly 30.
    events = [(at(10), at(11)), (at(12), at(13))]
    assert (at(11, 15), at(11, 45)) in slots_for(events)


def test_free_slot_of_29_minutes_is_dropped() -> None:
    events = [(at(10), at(11)), (at(11, 59), at(13))]
    slots = slots_for(events)
    assert slots == [(at(8), at(9, 45)), (at(13, 15), at(22))]


def test_30_minute_gap_between_events_is_consumed_by_buffers() -> None:
    # The raw gap is 30 min, but the buffers either side use all of it.
    events = [(at(10), at(11)), (at(11, 30), at(12))]
    assert slots_for(events) == [(at(8), at(9, 45)), (at(12, 15), at(22))]


def test_event_spanning_midnight_blocks_both_days() -> None:
    next_day = DAY + timedelta(days=1)
    events = [(at(21), at(9, day=next_day))]
    assert find_free_slots(events, DAY, next_day) == [
        (at(8), at(20, 45)),
        (at(9, 15, day=next_day), at(22, day=next_day)),
    ]


def test_multi_day_range_returns_slots_in_order_per_day() -> None:
    next_day = DAY + timedelta(days=1)
    events = [(at(10, day=next_day), at(11, day=next_day))]
    assert find_free_slots(events, DAY, next_day) == [
        (at(8), at(22)),
        (at(8, day=next_day), at(9, 45, day=next_day)),
        (at(11, 15, day=next_day), at(22, day=next_day)),
    ]


def test_end_day_before_start_day_returns_no_slots() -> None:
    assert find_free_slots([], DAY, DAY - timedelta(days=1)) == []


def test_utc_events_are_placed_in_london_time_during_bst() -> None:
    summer = date(2026, 7, 1)  # BST: London is UTC+1
    event = (
        datetime(2026, 7, 1, 9, tzinfo=UTC),
        datetime(2026, 7, 1, 10, tzinfo=UTC),
    )  # 10:00-11:00 local
    assert find_free_slots([event], summer, summer) == [
        (at(8, day=summer), at(9, 45, day=summer)),
        (at(11, 15, day=summer), at(22, day=summer)),
    ]


def test_returned_slots_are_in_the_requested_time_zone() -> None:
    (start, end), *_ = slots_for([])
    assert start.tzinfo == LONDON and end.tzinfo == LONDON


def test_custom_settings_are_respected() -> None:
    events = [(at(10), at(11)), (at(11, 45), at(13))]
    slots = slots_for(
        events,
        planning_start=time(9),
        planning_end=time(17),
        min_slot=timedelta(minutes=60),
        buffer=timedelta(0),
    )
    # The 45-min gap 11:00-11:45 is below the 60-min minimum.
    assert slots == [(at(9), at(10)), (at(13), at(17))]


def test_naive_datetimes_are_rejected() -> None:
    naive = (datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 11))
    with pytest.raises(ValueError, match="time zone"):
        slots_for([naive])
