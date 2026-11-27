from collections.abc import Iterable
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.services.timeutils import LONDON, Interval, local_day_utc, to_utc

DEFAULT_DAILY_LIMIT = timedelta(hours=8)


def daily_totals(
    events: Iterable[Interval],
    start_day: date,
    end_day: date,
    *,
    tz: ZoneInfo = LONDON,
) -> dict[date, timedelta]:
    """Return total scheduled event time for each local day in the range.

    Events crossing midnight are split between days. Overlapping events are
    each counted in full, because the time is booked twice.
    """
    utc_events = [(to_utc(start), to_utc(end)) for start, end in events]
    totals = {}
    day = start_day
    while day <= end_day:
        day_start, day_end = local_day_utc(day, tz)
        totals[day] = sum(
            (
                min(end, day_end) - max(start, day_start)
                for start, end in utc_events
                if start < day_end and end > day_start
            ),
            timedelta(0),
        )
        day += timedelta(days=1)
    return totals


def find_overloaded_days(
    events: Iterable[Interval],
    start_day: date,
    end_day: date,
    *,
    tz: ZoneInfo = LONDON,
    daily_limit: timedelta = DEFAULT_DAILY_LIMIT,
) -> list[tuple[date, timedelta]]:
    """Return (day, total) for each day whose scheduled time exceeds the limit."""
    totals = daily_totals(events, start_day, end_day, tz=tz)
    return [(day, total) for day, total in totals.items() if total > daily_limit]
