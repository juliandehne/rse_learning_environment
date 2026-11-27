from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.models import Event
from app.services.events import (
    InvalidEvent,
    event_to_dict,
    parse_event_input,
    parse_local_datetime,
    week_range,
)

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")


def valid(**overrides: object) -> dict[str, object]:
    data = {
        "title": "Algorithms lecture",
        "category": "lecture",
        "start": "2026-12-01T10:00",
        "end": "2026-12-01T11:00",
        "notes": "",
    }
    return {**data, **overrides}


def test_valid_input_is_parsed_as_london_time() -> None:
    fields = parse_event_input(valid())
    assert fields.title == "Algorithms lecture"
    assert fields.category == "lecture"
    assert fields.start == datetime(2026, 12, 1, 10, tzinfo=LONDON)
    assert fields.end == datetime(2026, 12, 1, 11, tzinfo=LONDON)


def test_title_and_notes_are_trimmed() -> None:
    fields = parse_event_input(valid(title="  Shift  ", notes="  bring ID "))
    assert (fields.title, fields.notes) == ("Shift", "bring ID")


def test_missing_notes_become_empty_text() -> None:
    data = valid()
    del data["notes"]
    assert parse_event_input(data).notes == ""


@pytest.mark.parametrize("title", [None, "", "   ", 42])
def test_title_is_required(title: object) -> None:
    with pytest.raises(InvalidEvent, match="title"):
        parse_event_input(valid(title=title))


def test_overlong_title_is_rejected() -> None:
    with pytest.raises(InvalidEvent, match="200"):
        parse_event_input(valid(title="x" * 201))


@pytest.mark.parametrize("category", [None, "", "meeting", "LECTURE"])
def test_category_must_be_one_of_the_five(category: object) -> None:
    with pytest.raises(InvalidEvent, match="category"):
        parse_event_input(valid(category=category))


def test_overlong_notes_are_rejected() -> None:
    with pytest.raises(InvalidEvent, match="2000"):
        parse_event_input(valid(notes="x" * 2001))


@pytest.mark.parametrize("end", ["2026-12-01T10:00", "2026-12-01T09:00"])
def test_end_must_be_after_start(end: str) -> None:
    with pytest.raises(InvalidEvent, match="after the start"):
        parse_event_input(valid(end=end))


@pytest.mark.parametrize("value", [None, "", "tomorrow", "2026-13-01T10:00", 5])
def test_bad_times_are_rejected(value: object) -> None:
    with pytest.raises(InvalidEvent):
        parse_local_datetime(value)


def test_times_with_an_offset_keep_it() -> None:
    moment = parse_local_datetime("2026-07-01T09:00:00+00:00")
    assert moment == datetime(2026, 7, 1, 9, tzinfo=UTC)


def test_summer_local_time_is_one_hour_ahead_of_utc() -> None:
    moment = parse_local_datetime("2026-07-01T10:00")
    assert moment.astimezone(UTC) == datetime(2026, 7, 1, 9, tzinfo=UTC)


def test_event_to_dict_shows_london_wall_clock_time_and_labels() -> None:
    event = Event(
        id=7,
        title="Bar shift",
        start=datetime(2026, 7, 1, 17, tzinfo=UTC),
        end=datetime(2026, 7, 1, 21, tzinfo=UTC),
        category="work",
        source="local",
        notes="",
    )
    assert event_to_dict(event) == {
        "id": 7,
        "title": "Bar shift",
        "start": "2026-07-01T18:00:00",
        "end": "2026-07-01T22:00:00",
        "category": "work",
        "category_label": "Work shift",
        "category_icon": "💼",
        "source": "local",
        "notes": "",
        "read_only": False,
    }


def test_ics_events_are_marked_read_only() -> None:
    event = Event(
        1,
        "Imported",
        datetime(2026, 12, 1, 9, tzinfo=UTC),
        datetime(2026, 12, 1, 10, tzinfo=UTC),
        "lecture",
        "ics",
        "",
    )
    assert event_to_dict(event)["read_only"] is True


@pytest.mark.parametrize(
    "day", [date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 6)]
)
def test_week_runs_monday_to_next_monday(day: date) -> None:
    assert week_range(day) == (date(2026, 11, 30), date(2026, 12, 7))
