from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.integrations.common import ALL_DAY, CANCELLED
from app.services.google_sync import SyncSummary, sync_window

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")


def test_window_runs_from_a_week_ago_to_eight_weeks_ahead() -> None:
    assert sync_window(date(2026, 11, 30)) == (
        datetime(2026, 11, 23, tzinfo=LONDON),
        datetime(2027, 1, 26, tzinfo=LONDON),
    )


def test_summary_describes_synced_and_skipped_events() -> None:
    summary = SyncSummary(
        synced=4,
        first_day=date(2026, 11, 23),
        last_day=date(2027, 1, 25),
        skipped={ALL_DAY: 1, CANCELLED: 2},
    )
    assert summary.describe() == (
        "Synced 4 events from Google Calendar (23 Nov 2026 to 25 Jan 2027). "
        "Skipped 1 all-day event (not supported yet), 2 cancelled events."
    )


def test_summary_uses_singular_for_one_event() -> None:
    summary = SyncSummary(1, date(2026, 11, 23), date(2027, 1, 25))
    assert summary.describe().startswith("Synced 1 event from")
