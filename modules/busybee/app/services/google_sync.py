"""Connecting to Google Calendar and copying its events into BusyBee (pull only)."""

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app import models
from app.integrations import google_calendar
from app.integrations.google_calendar import GoogleCalendarError
from app.services.events import (
    CATEGORIES,
    MAX_NOTES_LENGTH,
    MAX_TITLE_LENGTH,
    InvalidEvent,
)
from app.services.imports import skip_phrase
from app.services.timeutils import LONDON

GOOGLE_SOURCE = "google"
DAYS_BEFORE = 7
DAYS_AFTER = 56  # 8 weeks


def is_configured(secrets_path: str) -> bool:
    return Path(secrets_path).is_file()


def is_connected(token_path: str) -> bool:
    return Path(token_path).is_file()


def start_connect(secrets_path: str, redirect_uri: str) -> tuple[str, str, str]:
    """Return (Google sign-in URL, state, PKCE verifier)."""
    return google_calendar.authorization_url(secrets_path, redirect_uri)


def finish_connect(
    secrets_path: str,
    token_path: str,
    redirect_uri: str,
    state: str,
    code_verifier: str,
    callback_url: str,
) -> None:
    """Exchange the sign-in code for a token and store it."""
    credentials = google_calendar.exchange_code(
        secrets_path, redirect_uri, state, code_verifier, callback_url
    )
    google_calendar.save_credentials(credentials, token_path)


def disconnect(token_path: str) -> None:
    """Forget the stored token. Events already synced stay in BusyBee."""
    google_calendar.forget_credentials(token_path)


def sync_window(today: date, tz: ZoneInfo = LONDON) -> tuple[datetime, datetime]:
    """From local midnight a week ago to the end of the day 8 weeks ahead."""
    start = datetime.combine(today - timedelta(days=DAYS_BEFORE), time(0), tzinfo=tz)
    end = datetime.combine(today + timedelta(days=DAYS_AFTER + 1), time(0), tzinfo=tz)
    return start, end


def _today(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


@dataclass(frozen=True)
class SyncSummary:
    synced: int
    first_day: date
    last_day: date
    skipped: dict[str, int] = field(default_factory=dict)

    def describe(self) -> str:
        noun = "event" if self.synced == 1 else "events"
        message = (
            f"Synced {self.synced} {noun} from Google Calendar "
            f"({_short(self.first_day)} to {_short(self.last_day)})."
        )
        reasons = [skip_phrase(key, n) for key, n in self.skipped.items() if n]
        if reasons:
            message += " Skipped " + ", ".join(reasons) + "."
        return message


def _short(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def sync_now(
    conn: sqlite3.Connection,
    token_path: str,
    category: str,
    today: date | None = None,
    tz: ZoneInfo = LONDON,
) -> SyncSummary:
    """Replace BusyBee's copy of Google events in the sync window with fresh ones.

    Reads from Google only. Events deleted or moved in Google are removed or
    moved here; events outside the window and local events are untouched.
    """
    if category not in CATEGORIES:
        raise InvalidEvent("Please choose a category for Google Calendar events.")
    credentials = google_calendar.load_credentials(token_path)
    if credentials is None:
        raise GoogleCalendarError(
            "BusyBee isn't connected to Google Calendar. Please connect again."
        )
    today = today or _today(tz)
    start, end = sync_window(today, tz)
    service = google_calendar.build_service(credentials)
    fetched = google_calendar.list_events(service, start, end)
    models.replace_events(
        conn,
        GOOGLE_SOURCE,
        start,
        end,
        [
            {
                "title": event.title[:MAX_TITLE_LENGTH],
                "start": event.start,
                "end": event.end,
                "category": category,
                "notes": event.notes[:MAX_NOTES_LENGTH],
            }
            for event in fetched.events
        ],
    )
    return SyncSummary(
        synced=len(fetched.events),
        first_day=start.date(),
        last_day=(end - timedelta(days=1)).date(),
        skipped=dict(fetched.skipped),
    )
