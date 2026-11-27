from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.integrations.ics_import import (
    ALL_DAY,
    CANCELLED,
    NO_DURATION,
    RECURRING,
    UNTITLED,
    IcsError,
    parse_ics,
)

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")


def calendar(*events: str) -> bytes:
    body = "".join(f"BEGIN:VEVENT\n{e.strip()}\nEND:VEVENT\n" for e in events)
    return (
        f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//EN\n{body}END:VCALENDAR\n".encode()
    )


def test_event_with_tzid_keeps_its_time_zone() -> None:
    data = calendar(
        "DTSTART;TZID=Europe/London:20260701T100000\n"
        "DTEND;TZID=Europe/London:20260701T110000\nSUMMARY:Lecture"
    )
    [event] = parse_ics(data).events
    assert event.title == "Lecture"
    assert event.start.astimezone(UTC) == datetime(2026, 7, 1, 9, tzinfo=UTC)


def test_utc_times_are_kept() -> None:
    data = calendar("DTSTART:20261201T140000Z\nDTEND:20261201T150000Z\nSUMMARY:Lab")
    [event] = parse_ics(data).events
    assert event.start == datetime(2026, 12, 1, 14, tzinfo=UTC)


def test_floating_times_are_read_as_london_time() -> None:
    data = calendar("DTSTART:20260701T100000\nDTEND:20260701T110000\nSUMMARY:Gym")
    [event] = parse_ics(data).events
    assert event.start == datetime(2026, 7, 1, 10, tzinfo=LONDON)
    assert event.start.astimezone(UTC).hour == 9


def test_duration_is_used_when_there_is_no_end() -> None:
    data = calendar("DTSTART:20261201T090000Z\nDURATION:PT1H30M\nSUMMARY:Tutorial")
    [event] = parse_ics(data).events
    assert event.end == datetime(2026, 12, 1, 10, 30, tzinfo=UTC)


def test_missing_title_gets_a_placeholder() -> None:
    data = calendar("DTSTART:20261201T090000Z\nDTEND:20261201T100000Z")
    assert parse_ics(data).events[0].title == UNTITLED


def test_location_and_description_become_notes() -> None:
    data = calendar(
        "DTSTART:20261201T090000Z\nDTEND:20261201T100000Z\nSUMMARY:Talk\n"
        "LOCATION:Room 2\nDESCRIPTION:Bring a laptop"
    )
    assert parse_ics(data).events[0].notes == "Location: Room 2\nBring a laptop"


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (
            "DTSTART:20261201T090000Z\nDTEND:20261201T100000Z\nRRULE:FREQ=WEEKLY",
            RECURRING,
        ),
        (
            "DTSTART:20261208T090000Z\nDTEND:20261208T100000Z\n"
            "RECURRENCE-ID:20261208T090000Z",
            RECURRING,
        ),
        ("DTSTART;VALUE=DATE:20261201\nDTEND;VALUE=DATE:20261202", ALL_DAY),
        (
            "DTSTART:20261201T090000Z\nDTEND:20261201T100000Z\nSTATUS:CANCELLED",
            CANCELLED,
        ),
        ("DTSTART:20261201T090000Z", NO_DURATION),
        ("DTSTART:20261201T090000Z\nDTEND:20261201T090000Z", NO_DURATION),
        ("DTSTART:20261201T100000Z\nDTEND:20261201T090000Z", NO_DURATION),
        ("SUMMARY:No start", NO_DURATION),
    ],
)
def test_unsupported_events_are_skipped_and_counted(event: str, reason: str) -> None:
    result = parse_ics(calendar(event))
    assert result.events == []
    assert result.skipped == {reason: 1}


def test_todos_are_ignored() -> None:
    data = (
        b"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//t//EN\n"
        b"BEGIN:VTODO\nSUMMARY:Task\nEND:VTODO\nEND:VCALENDAR\n"
    )
    result = parse_ics(data)
    assert (result.events, dict(result.skipped)) == ([], {})


@pytest.mark.parametrize("data", [b"hello world", b"", b"BEGIN:VEVENT\nEND:VEVENT\n"])
def test_non_calendar_data_is_rejected(data: bytes) -> None:
    with pytest.raises(IcsError):
        parse_ics(data)
