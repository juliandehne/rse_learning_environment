import sqlite3
from datetime import UTC, datetime

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app import models

pytestmark = pytest.mark.integration


def payload(**overrides: object) -> dict[str, object]:
    data = {
        "title": "Algorithms lecture",
        "category": "lecture",
        "start": "2026-12-01T10:00",
        "end": "2026-12-01T11:00",
        "notes": "Room 2.14",
    }
    return {**data, **overrides}


def create(client: FlaskClient, **overrides: object) -> dict:
    response = client.post("/api/events", json=payload(**overrides))
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def db(app: Flask) -> sqlite3.Connection:
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def insert_ics_event(app: Flask) -> int:
    conn = db(app)
    event = models.insert_event(
        conn,
        title="Imported lecture",
        start=datetime(2026, 12, 2, 9, tzinfo=UTC),
        end=datetime(2026, 12, 2, 10, tzinfo=UTC),
        category="lecture",
        source="ics",
    )
    conn.close()
    return event.id


def test_create_returns_the_saved_event(client: FlaskClient) -> None:
    event = create(client)
    assert event["title"] == "Algorithms lecture"
    assert event["start"] == "2026-12-01T10:00:00"
    assert event["category_label"] == "Lecture"
    assert event["source"] == "local"
    assert event["read_only"] is False


def test_created_event_is_listed_in_its_week(client: FlaskClient) -> None:
    event = create(client)
    response = client.get("/api/events?start=2026-11-30&end=2026-12-07")
    assert response.status_code == 200
    assert [e["id"] for e in response.get_json()] == [event["id"]]


def test_events_outside_the_requested_range_are_not_listed(
    client: FlaskClient,
) -> None:
    create(client)
    response = client.get("/api/events?start=2026-12-07&end=2026-12-14")
    assert response.get_json() == []


def test_times_are_stored_in_utc(app: Flask, client: FlaskClient) -> None:
    create(client, start="2026-07-01T10:00", end="2026-07-01T11:00")
    row = db(app).execute('SELECT "start", "end" FROM events').fetchone()
    assert tuple(row) == ("2026-07-01T09:00:00+00:00", "2026-07-01T10:00:00+00:00")


def test_client_cannot_choose_the_source(client: FlaskClient) -> None:
    assert create(client, source="ics")["source"] == "local"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"title": ""}, "title"),
        ({"category": "meeting"}, "category"),
        ({"end": "2026-12-01T09:00"}, "after the start"),
        ({"start": "not a time"}, "valid date"),
    ],
)
def test_invalid_events_are_rejected_with_a_message(
    client: FlaskClient, overrides: dict, message: str
) -> None:
    response = client.post("/api/events", json=payload(**overrides))
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_non_json_body_is_rejected(client: FlaskClient) -> None:
    response = client.post("/api/events", data="title=x")
    assert response.status_code == 400


def test_update_changes_the_event(client: FlaskClient) -> None:
    event = create(client)
    response = client.put(
        f"/api/events/{event['id']}",
        json=payload(
            title="Moved lecture", start="2026-12-01T14:00", end="2026-12-01T15:00"
        ),
    )
    assert response.status_code == 200
    updated = response.get_json()
    assert (updated["title"], updated["start"]) == (
        "Moved lecture",
        "2026-12-01T14:00:00",
    )


def test_invalid_update_leaves_the_event_unchanged(client: FlaskClient) -> None:
    event = create(client)
    response = client.put(f"/api/events/{event['id']}", json=payload(title=""))
    assert response.status_code == 400
    listed = client.get("/api/events?start=2026-11-30&end=2026-12-07").get_json()
    assert listed[0]["title"] == "Algorithms lecture"


def test_delete_removes_the_event(client: FlaskClient) -> None:
    event = create(client)
    assert client.delete(f"/api/events/{event['id']}").status_code == 204
    assert client.get("/api/events?start=2026-11-30&end=2026-12-07").get_json() == []


@pytest.mark.parametrize("method", ["put", "delete"])
def test_unknown_event_is_not_found(client: FlaskClient, method: str) -> None:
    response = getattr(client, method)("/api/events/999", json=payload())
    assert response.status_code == 404


@pytest.mark.parametrize("method", ["put", "delete"])
def test_ics_events_cannot_be_changed(
    app: Flask, client: FlaskClient, method: str
) -> None:
    event_id = insert_ics_event(app)
    response = getattr(client, method)(f"/api/events/{event_id}", json=payload())
    assert response.status_code == 403
    listed = client.get("/api/events?start=2026-11-30&end=2026-12-07").get_json()
    assert listed[0]["title"] == "Imported lecture"


@pytest.mark.parametrize(
    "query", ["", "?start=2026-11-30", "?start=bad&end=2026-12-07"]
)
def test_listing_needs_valid_dates(client: FlaskClient, query: str) -> None:
    assert client.get(f"/api/events{query}").status_code == 400


def test_summary_covers_the_week_containing_the_date(client: FlaskClient) -> None:
    create(client, start="2026-12-01T08:00", end="2026-12-01T13:00")
    create(
        client,
        title="Shift",
        category="work",
        start="2026-12-01T12:00",
        end="2026-12-01T17:00",
    )
    response = client.get("/api/summary?date=2026-12-03")
    assert response.status_code == 200
    summary = response.get_json()
    assert (summary["week_start"], summary["week_end"]) == ("2026-11-30", "2026-12-06")
    [conflict] = summary["conflicts"]
    assert (conflict["first"]["title"], conflict["second"]["title"]) == (
        "Algorithms lecture",
        "Shift",
    )
    assert summary["overloaded_days"] == [
        {"date": "2026-12-01", "minutes": 600, "limit_minutes": 480}
    ]
    tuesday = [s for s in summary["free_slots"] if s["start"].startswith("2026-12-01")]
    assert tuesday == [
        {"start": "2026-12-01T17:15:00", "end": "2026-12-01T22:00:00", "minutes": 285}
    ]


def test_summary_needs_a_valid_date(client: FlaskClient) -> None:
    assert client.get("/api/summary?date=soon").status_code == 400
