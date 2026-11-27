"""Read events from an iCalendar (.ics) file."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from icalendar import Calendar

from app.integrations.common import (
    ALL_DAY,
    CANCELLED,
    NO_DURATION,
    RECURRING,
    UNTITLED,
    ExternalEvent,
    FetchResult,
    join_notes,
)

LONDON = ZoneInfo("Europe/London")


class IcsError(ValueError):
    """The file is not a readable iCalendar file."""


def parse_ics(data: bytes, tz: ZoneInfo = LONDON) -> FetchResult:
    """Parse VEVENTs from .ics bytes.

    Times without a time zone ("floating") are read as `tz`. Recurring,
    all-day, cancelled and zero-length events are skipped and counted,
    because the prototype calendar can't show them yet.
    """
    try:
        calendar = Calendar.from_ical(data)
    except (ValueError, IndexError, KeyError) as error:
        raise IcsError("That file doesn't look like a valid .ics calendar.") from error
    if calendar.name != "VCALENDAR":
        raise IcsError("That file doesn't look like a valid .ics calendar.")

    result = FetchResult()
    for component in calendar.walk("VEVENT"):
        reason = _skip_reason(component)
        if reason:
            result.skipped[reason] += 1
            continue
        start = _aware(component.get("DTSTART").dt, tz)
        end = _end(component, start, tz)
        if end <= start:
            result.skipped[NO_DURATION] += 1
            continue
        result.events.append(
            ExternalEvent(_title(component), start, end, _notes(component))
        )
    return result


def _skip_reason(component) -> str | None:
    if "RRULE" in component or "RDATE" in component or "RECURRENCE-ID" in component:
        return RECURRING
    if str(component.get("STATUS", "")).upper() == "CANCELLED":
        return CANCELLED
    dtstart = component.get("DTSTART")
    if dtstart is None:
        return NO_DURATION
    if not isinstance(dtstart.dt, datetime):  # a plain date means all-day
        return ALL_DAY
    return None


def _aware(value: date | datetime, tz: ZoneInfo) -> datetime:
    if not isinstance(value, datetime):
        raise IcsError("An event mixes all-day and timed values.")
    return value.replace(tzinfo=tz) if value.tzinfo is None else value


def _end(component, start: datetime, tz: ZoneInfo) -> datetime:
    if "DTEND" in component:
        return _aware(component.get("DTEND").dt, tz)
    if "DURATION" in component:
        duration = component.get("DURATION").dt
        if isinstance(duration, timedelta):
            return start + duration
    return start  # no end given: zero length, skipped by the caller


def _title(component) -> str:
    return str(component.get("SUMMARY", "")).strip() or UNTITLED


def _notes(component) -> str:
    return join_notes(
        str(component.get("LOCATION", "")), str(component.get("DESCRIPTION", ""))
    )
