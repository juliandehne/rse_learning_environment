from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

Interval = tuple[datetime, datetime]

LONDON = ZoneInfo("Europe/London")


def to_utc(moment: datetime) -> datetime:
    """Convert an aware datetime to UTC; reject naive ones."""
    if moment.tzinfo is None:
        raise ValueError("Event times must include a time zone")
    return moment.astimezone(UTC)


def local_window_utc(day: date, tz: ZoneInfo, start: time, end: time) -> Interval:
    """Return `start`..`end` on a local `day` as a UTC interval."""
    return (
        datetime.combine(day, start, tzinfo=tz).astimezone(UTC),
        datetime.combine(day, end, tzinfo=tz).astimezone(UTC),
    )


def local_day_utc(day: date, tz: ZoneInfo) -> Interval:
    """Return local midnight to the next local midnight as a UTC interval.

    On a clock-change day this is 23 or 25 hours long.
    """
    return (
        datetime.combine(day, time(0), tzinfo=tz).astimezone(UTC),
        datetime.combine(day + timedelta(days=1), time(0), tzinfo=tz).astimezone(UTC),
    )


def to_local_naive_iso(moment: datetime, tz: ZoneInfo = LONDON) -> str:
    """Format as local wall-clock time without an offset, e.g. 2026-12-01T10:00:00.

    The browser shows these strings as-is, so times always appear in `tz`
    whatever time zone the viewer's computer uses.
    """
    return moment.astimezone(tz).replace(tzinfo=None).isoformat(timespec="seconds")
