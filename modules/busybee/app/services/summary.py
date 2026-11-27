"""The side-panel summary: free slots, conflicts and overload for one week."""

import sqlite3
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.models import Event
from app.services.conflicts import find_conflicts
from app.services.events import event_to_dict, list_events_between, week_range
from app.services.free_slots import find_free_slots
from app.services.timeutils import LONDON, to_local_naive_iso
from app.services.workload import DEFAULT_DAILY_LIMIT, find_overloaded_days


def _minutes(duration: timedelta) -> int:
    return int(duration.total_seconds() // 60)


def week_summary(
    events: list[Event], day: date, tz: ZoneInfo = LONDON
) -> dict[str, object]:
    """Summarise the Monday-to-Sunday week containing `day`.

    Uses the default scheduling settings until the Settings page stores them.
    """
    monday, next_monday = week_range(day)
    sunday = next_monday - timedelta(days=1)
    intervals = [(event.start, event.end) for event in events]
    return {
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "free_slots": [
            {
                "start": to_local_naive_iso(start, tz),
                "end": to_local_naive_iso(end, tz),
                "minutes": _minutes(end - start),
            }
            for start, end in find_free_slots(intervals, monday, sunday, tz=tz)
        ],
        "conflicts": [
            {"first": event_to_dict(a, tz), "second": event_to_dict(b, tz)}
            for a, b in find_conflicts(events)
        ],
        "overloaded_days": [
            {
                "date": overloaded_day.isoformat(),
                "minutes": _minutes(total),
                "limit_minutes": _minutes(DEFAULT_DAILY_LIMIT),
            }
            for overloaded_day, total in find_overloaded_days(
                intervals, monday, sunday, tz=tz
            )
        ],
    }


def load_week_summary(
    conn: sqlite3.Connection, day: date, tz: ZoneInfo = LONDON
) -> dict[str, object]:
    """Load the week's events from the database and summarise them."""
    monday, next_monday = week_range(day)
    return week_summary(list_events_between(conn, monday, next_monday, tz), day, tz)
