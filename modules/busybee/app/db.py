import sqlite3
from pathlib import Path

from flask import Flask, current_app, g

from app.models import init_schema


def get_db() -> sqlite3.Connection:
    """Return this request's SQLite connection, opening it if needed."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def _close_db(_error: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app: Flask) -> None:
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        init_schema(conn)
    finally:
        conn.close()
    app.teardown_appcontext(_close_db)
