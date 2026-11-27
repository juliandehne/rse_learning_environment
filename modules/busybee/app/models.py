"""SQLite storage for events. Times are stored as UTC ISO 8601 strings."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

# "start" and "end" are quoted because END is an SQL keyword.
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    "start" TEXT NOT NULL,
    "end" TEXT NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'local',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_start ON events ("start");
"""


@dataclass(frozen=True)
class Event:
    id: int
    title: str
    start: datetime
    end: datetime
    category: str
    source: str
    notes: str


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _to_db(moment: datetime) -> str:
    # One fixed format, so string comparison in SQL matches time order.
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _to_event(row: sqlite3.Row) -> Event:
    return Event(
        id=row["id"],
        title=row["title"],
        start=datetime.fromisoformat(row["start"]),
        end=datetime.fromisoformat(row["end"]),
        category=row["category"],
        source=row["source"],
        notes=row["notes"],
    )


def get_event(conn: sqlite3.Connection, event_id: int) -> Event | None:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    return _to_event(row) if row else None


def list_events(
    conn: sqlite3.Connection, start: datetime, end: datetime
) -> list[Event]:
    """Return events that overlap start..end, earliest first."""
    rows = conn.execute(
        'SELECT * FROM events WHERE "start" < ? AND "end" > ? ORDER BY "start", id',
        (_to_db(end), _to_db(start)),
    ).fetchall()
    return [_to_event(row) for row in rows]


def insert_event(
    conn: sqlite3.Connection,
    *,
    title: str,
    start: datetime,
    end: datetime,
    category: str,
    notes: str = "",
    source: str = "local",
) -> Event:
    cursor = conn.execute(
        'INSERT INTO events (title, "start", "end", category, source, notes)'
        " VALUES (?, ?, ?, ?, ?, ?)",
        (title, _to_db(start), _to_db(end), category, source, notes),
    )
    conn.commit()
    return get_event(conn, cursor.lastrowid)


def update_event(
    conn: sqlite3.Connection,
    event_id: int,
    *,
    title: str,
    start: datetime,
    end: datetime,
    category: str,
    notes: str,
) -> Event:
    conn.execute(
        'UPDATE events SET title = ?, "start" = ?, "end" = ?, category = ?,'
        " notes = ? WHERE id = ?",
        (title, _to_db(start), _to_db(end), category, notes, event_id),
    )
    conn.commit()
    return get_event(conn, event_id)


def delete_event(conn: sqlite3.Connection, event_id: int) -> None:
    conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
    conn.commit()


def event_keys(
    conn: sqlite3.Connection, source: str
) -> set[tuple[str, datetime, datetime]]:
    """Return (title, start, end) for every event from `source`."""
    rows = conn.execute(
        'SELECT title, "start", "end" FROM events WHERE source = ?', (source,)
    ).fetchall()
    return {
        (
            row["title"],
            datetime.fromisoformat(row["start"]),
            datetime.fromisoformat(row["end"]),
        )
        for row in rows
    }


_INSERT = (
    'INSERT INTO events (title, "start", "end", category, source, notes)'
    " VALUES (?, ?, ?, ?, ?, ?)"
)


def _rows(events: list[dict[str, object]], source: str) -> list[tuple]:
    return [
        (
            e["title"],
            _to_db(e["start"]),
            _to_db(e["end"]),
            e["category"],
            source,
            e["notes"],
        )
        for e in events
    ]


def insert_events(
    conn: sqlite3.Connection, events: list[dict[str, object]], source: str
) -> None:
    """Insert many events in one transaction: all are saved or none are."""
    with conn:
        conn.executemany(_INSERT, _rows(events, source))


def replace_events(
    conn: sqlite3.Connection,
    source: str,
    start: datetime,
    end: datetime,
    events: list[dict[str, object]],
) -> None:
    """Swap every `source` event overlapping start..end for `events`, atomically."""
    with conn:
        conn.execute(
            'DELETE FROM events WHERE source = ? AND "start" < ? AND "end" > ?',
            (source, _to_db(end), _to_db(start)),
        )
        conn.executemany(_INSERT, _rows(events, source))
