"""Importing events from .ics files."""

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app import models
from app.integrations.common import ALL_DAY, CANCELLED, NO_DURATION, RECURRING
from app.integrations.ics_import import IcsError, parse_ics
from app.services.events import (
    CATEGORIES,
    MAX_NOTES_LENGTH,
    MAX_TITLE_LENGTH,
    InvalidEvent,
)
from app.services.timeutils import LONDON

ICS_SOURCE = "ics"

# Singular / plural wording for each skip reason.
_SKIP_WORDING = {
    RECURRING: ("recurring event", "recurring events", " (not supported yet)"),
    ALL_DAY: ("all-day event", "all-day events", " (not supported yet)"),
    CANCELLED: ("cancelled event", "cancelled events", ""),
    NO_DURATION: ("event with no end time", "events with no end time", ""),
}


def skip_phrase(reason: str, count: int) -> str:
    singular, plural, note = _SKIP_WORDING[reason]
    return f"{count} {singular if count == 1 else plural}{note}"


@dataclass(frozen=True)
class ImportSummary:
    imported: int
    duplicates: int = 0
    skipped: dict[str, int] = field(default_factory=dict)

    def describe(self, filename: str) -> str:
        """A short sentence for the user about what happened."""
        name = filename or "the file"
        if self.imported:
            noun = "event" if self.imported == 1 else "events"
            message = f"Imported {self.imported} {noun} from {name}."
        else:
            message = f"No new events were imported from {name}."
        reasons = [skip_phrase(key, n) for key, n in self.skipped.items() if n]
        if self.duplicates:
            reasons.append(f"{self.duplicates} already imported")
        if reasons:
            message += " Skipped " + ", ".join(reasons) + "."
        return message


def _utc_seconds(moment: datetime) -> datetime:
    # Match how the database stores times, so duplicates compare equal.
    return moment.astimezone(UTC).replace(microsecond=0)


def import_ics(
    conn: sqlite3.Connection, data: bytes, category: str, tz: ZoneInfo = LONDON
) -> ImportSummary:
    """Save the timed events from an .ics file as read-only events.

    Events already imported (same title, start and end) are skipped, so
    importing the same file twice doesn't create duplicates.
    """
    if category not in CATEGORIES:
        raise InvalidEvent("Please choose a category for the imported events.")
    if not data:
        raise InvalidEvent("Please choose an .ics file to import.")
    try:
        parsed = parse_ics(data, tz)
    except IcsError as error:
        raise InvalidEvent(str(error)) from error

    seen = models.event_keys(conn, ICS_SOURCE)
    new_events = []
    duplicates = 0
    for event in parsed.events:
        title = event.title[:MAX_TITLE_LENGTH]
        key = (title, _utc_seconds(event.start), _utc_seconds(event.end))
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        new_events.append(
            {
                "title": title,
                "start": event.start,
                "end": event.end,
                "category": category,
                "notes": event.notes[:MAX_NOTES_LENGTH],
            }
        )
    models.insert_events(conn, new_events, ICS_SOURCE)
    return ImportSummary(len(new_events), duplicates, dict(parsed.skipped))
