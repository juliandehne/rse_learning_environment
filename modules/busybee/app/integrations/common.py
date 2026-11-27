"""Types shared by the calendar integrations (.ics files, Google Calendar)."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

UNTITLED = "Untitled event"

# Why an event was not imported; services turn these into user-facing text.
RECURRING = "recurring"
ALL_DAY = "all_day"
CANCELLED = "cancelled"
NO_DURATION = "no_duration"


@dataclass(frozen=True)
class ExternalEvent:
    title: str
    start: datetime
    end: datetime
    notes: str


@dataclass
class FetchResult:
    events: list[ExternalEvent] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)


def join_notes(location: str, description: str) -> str:
    parts = []
    if location.strip():
        parts.append(f"Location: {location.strip()}")
    if description.strip():
        parts.append(description.strip())
    return "\n".join(parts)
