from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.services.conflicts import find_conflicts

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")
DAY = date(2026, 12, 1)


@dataclass(frozen=True)
class FakeEvent:
    id: str
    start: datetime
    end: datetime


def ev(id: str, start: tuple[int, int], end: tuple[int, int]) -> FakeEvent:
    return FakeEvent(
        id,
        datetime.combine(DAY, time(*start), tzinfo=LONDON),
        datetime.combine(DAY, time(*end), tzinfo=LONDON),
    )


def ids(conflicts: list[tuple[FakeEvent, FakeEvent]]) -> list[tuple[str, str]]:
    return [(a.id, b.id) for a, b in conflicts]


def test_no_events_means_no_conflicts() -> None:
    assert find_conflicts([]) == []


def test_separate_events_do_not_conflict() -> None:
    events = [ev("a", (9, 0), (10, 0)), ev("b", (11, 0), (12, 0))]
    assert find_conflicts(events) == []


def test_back_to_back_events_do_not_conflict() -> None:
    events = [ev("a", (9, 0), (10, 0)), ev("b", (10, 0), (11, 0))]
    assert find_conflicts(events) == []


def test_partial_overlap_is_a_conflict() -> None:
    events = [ev("a", (9, 0), (10, 30)), ev("b", (10, 0), (11, 0))]
    assert ids(find_conflicts(events)) == [("a", "b")]


def test_one_minute_overlap_is_a_conflict() -> None:
    events = [ev("a", (9, 0), (10, 1)), ev("b", (10, 0), (11, 0))]
    assert ids(find_conflicts(events)) == [("a", "b")]


def test_event_inside_another_is_a_conflict() -> None:
    events = [ev("a", (9, 0), (17, 0)), ev("b", (12, 0), (13, 0))]
    assert ids(find_conflicts(events)) == [("a", "b")]


def test_identical_times_are_a_conflict() -> None:
    events = [ev("a", (9, 0), (10, 0)), ev("b", (9, 0), (10, 0))]
    assert ids(find_conflicts(events)) == [("a", "b")]


def test_every_overlapping_pair_is_reported() -> None:
    events = [
        ev("a", (9, 0), (12, 0)),
        ev("b", (10, 0), (13, 0)),
        ev("c", (11, 0), (14, 0)),
    ]
    assert ids(find_conflicts(events)) == [("a", "b"), ("a", "c"), ("b", "c")]


def test_chain_only_reports_pairs_that_actually_overlap() -> None:
    events = [
        ev("a", (9, 0), (10, 30)),
        ev("b", (10, 0), (11, 30)),
        ev("c", (11, 0), (12, 0)),
    ]
    assert ids(find_conflicts(events)) == [("a", "b"), ("b", "c")]


def test_pairs_are_ordered_by_start_time_whatever_the_input_order() -> None:
    events = [ev("late", (10, 0), (11, 0)), ev("early", (9, 0), (10, 30))]
    assert ids(find_conflicts(events)) == [("early", "late")]


def test_events_in_different_time_zones_are_compared_by_real_time() -> None:
    summer = date(2026, 7, 1)  # BST: London is UTC+1
    local = FakeEvent(
        "local",
        datetime.combine(summer, time(10), tzinfo=LONDON),
        datetime.combine(summer, time(11), tzinfo=LONDON),
    )
    utc = FakeEvent(  # 10:30-11:30 London time
        "utc",
        datetime(2026, 7, 1, 9, 30, tzinfo=UTC),
        datetime(2026, 7, 1, 10, 30, tzinfo=UTC),
    )
    assert ids(find_conflicts([utc, local])) == [("local", "utc")]


def test_naive_datetimes_are_rejected() -> None:
    naive = FakeEvent("a", datetime(2026, 12, 1, 9), datetime(2026, 12, 1, 10))
    with pytest.raises(ValueError, match="time zone"):
        find_conflicts([naive, ev("b", (9, 0), (10, 0))])
