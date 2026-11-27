"""Validating, saving and serialising calendar events."""

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app import models
from app.models import Event
from app.services.timeutils import LONDON, to_local_naive_iso

# Each category has a colour (in CSS) and always a text label and icon,
# so meaning never depends on colour alone.
CATEGORIES: dict[str, dict[str, str]] = {
    "lecture": {"label": "Lecture", "icon": "🎓"},
    "coursework": {"label": "Coursework", "icon": "📝"},
    "work": {"label": "Work shift", "icon": "💼"},
    "career": {"label": "Career", "icon": "🧭"},
    "personal": {"label": "Personal", "icon": "🏠"},
}
# Copies of other calendars: change them at the source, then import/sync again.
READ_ONLY_SOURCES = {"ics", "google"}
MAX_TITLE_LENGTH = 200
MAX_NOTES_LENGTH = 2000


class EventError(Exception):
    """Base class for errors that are safe to show to the user."""


class InvalidEvent(EventError):
    pass


class EventNotFound(EventError):
    pass


class ReadOnlyEvent(EventError):
    pass


@dataclass(frozen=True)
class EventInput:
    title: str
    start: datetime
    end: datetime
    category: str
    notes: str


def parse_local_datetime(value: object, tz: ZoneInfo = LONDON) -> datetime:
    """Parse an ISO date-time; times without an offset are read as `tz`."""
    if not isinstance(value, str) or not value:
        raise InvalidEvent("Start and end times are required.")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as error:
        raise InvalidEvent(f"'{value}' is not a valid date and time.") from error
    return moment.replace(tzinfo=tz) if moment.tzinfo is None else moment


def parse_event_input(data: Mapping[str, object], tz: ZoneInfo = LONDON) -> EventInput:
    """Validate user-supplied event fields. Raises InvalidEvent with a message."""
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise InvalidEvent("Please give the event a title.")
    if len(title.strip()) > MAX_TITLE_LENGTH:
        raise InvalidEvent(f"Titles can be at most {MAX_TITLE_LENGTH} characters.")

    category = data.get("category")
    if category not in CATEGORIES:
        raise InvalidEvent("Please choose a category.")

    notes = data.get("notes") or ""
    if not isinstance(notes, str):
        raise InvalidEvent("Notes must be text.")
    if len(notes) > MAX_NOTES_LENGTH:
        raise InvalidEvent(f"Notes can be at most {MAX_NOTES_LENGTH} characters.")

    start = parse_local_datetime(data.get("start"), tz)
    end = parse_local_datetime(data.get("end"), tz)
    if end <= start:
        raise InvalidEvent("The end time must be after the start time.")

    return EventInput(title.strip(), start, end, category, notes.strip())


def event_to_dict(event: Event, tz: ZoneInfo = LONDON) -> dict[str, object]:
    """Serialise for the browser, with times as local wall-clock strings."""
    category = CATEGORIES.get(event.category, {"label": event.category, "icon": ""})
    return {
        "id": event.id,
        "title": event.title,
        "start": to_local_naive_iso(event.start, tz),
        "end": to_local_naive_iso(event.end, tz),
        "category": event.category,
        "category_label": category["label"],
        "category_icon": category["icon"],
        "source": event.source,
        "notes": event.notes,
        "read_only": event.source in READ_ONLY_SOURCES,
    }


def list_events_between(
    conn: sqlite3.Connection, start_day: date, end_day: date, tz: ZoneInfo = LONDON
) -> list[Event]:
    """Return events overlapping local days start_day up to (not incl.) end_day."""
    start = datetime.combine(start_day, time(0), tzinfo=tz)
    end = datetime.combine(end_day, time(0), tzinfo=tz)
    return models.list_events(conn, start, end)


def create_event(conn: sqlite3.Connection, data: Mapping[str, object]) -> Event:
    """Validate and save a new local event."""
    fields = parse_event_input(data)
    return models.insert_event(conn, **vars(fields))


def update_event(
    conn: sqlite3.Connection, event_id: int, data: Mapping[str, object]
) -> Event:
    """Validate and save changes to an editable event."""
    _get_editable(conn, event_id)
    fields = parse_event_input(data)
    return models.update_event(conn, event_id, **vars(fields))


def delete_event(conn: sqlite3.Connection, event_id: int) -> None:
    """Delete an editable event."""
    _get_editable(conn, event_id)
    models.delete_event(conn, event_id)


def _get_editable(conn: sqlite3.Connection, event_id: int) -> Event:
    event = models.get_event(conn, event_id)
    if event is None:
        raise EventNotFound("That event no longer exists.")
    if event.source in READ_ONLY_SOURCES:
        raise ReadOnlyEvent(
            "Imported .ics and Google Calendar events are read-only in BusyBee."
        )
    return event


def week_range(day: date) -> tuple[date, date]:
    """Return (Monday, next Monday) for the week containing `day`."""
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=7)
