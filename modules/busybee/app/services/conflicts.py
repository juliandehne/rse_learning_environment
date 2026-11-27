from datetime import datetime
from typing import Protocol, TypeVar

from app.services.timeutils import to_utc


class Timed(Protocol):
    @property
    def start(self) -> datetime: ...

    @property
    def end(self) -> datetime: ...


E = TypeVar("E", bound=Timed)


def find_conflicts(events: list[E]) -> list[tuple[E, E]]:
    """Return every pair of events where one starts before the other ends.

    Events that only touch (one ends exactly when the next starts) do not
    conflict. Pairs are ordered by start time, earlier event first.
    """
    timed = sorted(
        ((to_utc(e.start), to_utc(e.end), e) for e in events),
        key=lambda item: (item[0], item[1]),
    )
    conflicts = []
    for i, (_, end_a, a) in enumerate(timed):
        for start_b, _, b in timed[i + 1 :]:
            if start_b >= end_a:
                break  # sorted by start, so no later event can overlap `a`
            conflicts.append((a, b))
    return conflicts
