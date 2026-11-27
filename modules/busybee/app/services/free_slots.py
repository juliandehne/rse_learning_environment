from collections.abc import Iterable
from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

from app.services.timeutils import LONDON, Interval, local_window_utc, to_utc


def find_free_slots(
    events: Iterable[Interval],
    start_day: date,
    end_day: date,
    *,
    tz: ZoneInfo = LONDON,
    planning_start: time = time(8),
    planning_end: time = time(22),
    min_slot: timedelta = timedelta(minutes=30),
    buffer: timedelta = timedelta(minutes=15),
) -> list[Interval]:
    """Return free slots from start_day to end_day (inclusive), earliest first.

    A free slot is a gap inside each day's planning hours, after removing every
    event plus `buffer` either side, that lasts at least `min_slot`. Event times
    must be time-zone aware. Slots are returned in `tz`.
    """
    blocked = _merge(_padded_utc(events, buffer))
    slots: list[Interval] = []
    day = start_day
    while day <= end_day:
        window = local_window_utc(day, tz, planning_start, planning_end)
        slots.extend(
            (start.astimezone(tz), end.astimezone(tz))
            for start, end in _gaps(window, blocked)
            if end - start >= min_slot
        )
        day += timedelta(days=1)
    return slots


def _padded_utc(events: Iterable[Interval], buffer: timedelta) -> list[Interval]:
    # UTC avoids wall-clock comparisons between same-zone datetimes across DST.
    return [(to_utc(start) - buffer, to_utc(end) + buffer) for start, end in events]


def _merge(intervals: list[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _gaps(window: Interval, blocked: list[Interval]) -> list[Interval]:
    window_start, window_end = window
    gaps = []
    cursor = window_start
    for start, end in blocked:
        if end <= cursor or start >= window_end:
            continue
        if start > cursor:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < window_end:
        gaps.append((cursor, window_end))
    return gaps
