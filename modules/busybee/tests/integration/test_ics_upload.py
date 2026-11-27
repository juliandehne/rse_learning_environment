from io import BytesIO
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent.parent / "fixtures"
WEEK = "/api/events?start=2026-11-30&end=2026-12-07"


def upload(client: FlaskClient, fixture: str | None, category: str = "lecture") -> str:
    """Upload a fixture file and return the settings page text shown afterwards."""
    data: dict[str, object] = {"category": category}
    if fixture is not None:
        data["ics_file"] = (BytesIO((FIXTURES / fixture).read_bytes()), fixture)
    response = client.post(
        "/settings/import-ics",
        data=data,
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert response.request.path == "/settings"
    return response.get_data(as_text=True)


def listed(client: FlaskClient) -> list[dict]:
    return client.get(WEEK).get_json()


def test_settings_page_has_an_accessible_import_form(client: FlaskClient) -> None:
    html = client.get("/settings").get_data(as_text=True)
    assert '<label for="ics-file">' in html
    assert 'id="ics-file" name="ics_file" type="file"' in html
    assert '<label for="ics-category">' in html


def test_timetable_import_saves_read_only_events_in_london_time(
    client: FlaskClient,
) -> None:
    page = upload(client, "timetable.ics", category="coursework")
    assert "Imported 3 events from timetable.ics." in page

    events = listed(client)
    assert [(e["title"], e["start"], e["end"]) for e in events] == [
        ("COMP101 Lecture: Algorithms", "2026-11-30T10:00:00", "2026-11-30T11:00:00"),
        ("COMP102 Lab", "2026-12-01T14:00:00", "2026-12-01T16:00:00"),
        ("MATH201 Tutorial", "2026-12-02T09:00:00", "2026-12-02T10:30:00"),
    ]
    assert {e["source"] for e in events} == {"ics"}
    assert {e["category"] for e in events} == {"coursework"}
    assert all(e["read_only"] for e in events)
    assert events[0]["notes"] == (
        "Location: Example Building, Room 1.01\nFake fixture event for tests."
    )


def test_imported_events_cannot_be_edited_or_deleted(client: FlaskClient) -> None:
    upload(client, "timetable.ics")
    event_id = listed(client)[0]["id"]
    assert client.delete(f"/api/events/{event_id}").status_code == 403
    assert len(listed(client)) == 3


def test_importing_the_same_file_twice_skips_duplicates(client: FlaskClient) -> None:
    upload(client, "timetable.ics")
    page = upload(client, "timetable.ics")
    assert "No new events were imported from timetable.ics." in page
    assert "Skipped 3 already imported." in page
    assert len(listed(client)) == 3


def test_unsupported_events_are_skipped_and_reported(client: FlaskClient) -> None:
    page = upload(client, "mixed.ics")
    assert "Imported 2 events from mixed.ics." in page
    assert "1 recurring event (not supported yet)" in page
    assert "1 all-day event (not supported yet)" in page
    assert "1 cancelled event" in page
    assert "1 event with no end time" in page
    assert [e["title"] for e in listed(client)] == ["Careers fair", "Untitled event"]


def test_imported_events_feed_the_week_summary(client: FlaskClient) -> None:
    upload(client, "timetable.ics")
    summary = client.get("/api/summary?date=2026-11-30").get_json()
    monday = [s for s in summary["free_slots"] if s["start"].startswith("2026-11-30")]
    assert [(s["start"], s["end"]) for s in monday] == [
        ("2026-11-30T08:00:00", "2026-11-30T09:45:00"),
        ("2026-11-30T11:15:00", "2026-11-30T22:00:00"),
    ]


def test_empty_calendar_imports_nothing(client: FlaskClient) -> None:
    page = upload(client, "empty.ics")
    assert "No new events were imported from empty.ics." in page
    assert listed(client) == []


def test_invalid_file_shows_an_error_and_saves_nothing(client: FlaskClient) -> None:
    page = upload(client, "not_a_calendar.ics")
    assert "Error:" in page
    assert "doesn&#39;t look like a valid .ics calendar" in page
    assert 'role="alert"' in page
    assert listed(client) == []


def test_missing_file_shows_an_error(client: FlaskClient) -> None:
    page = upload(client, None)
    assert "Please choose an .ics file to import." in page


def test_unknown_category_shows_an_error_and_saves_nothing(
    client: FlaskClient,
) -> None:
    page = upload(client, "timetable.ics", category="meeting")
    assert "Please choose a category" in page
    assert listed(client) == []


def test_oversized_file_shows_an_error(app: Flask, client: FlaskClient) -> None:
    app.config["MAX_CONTENT_LENGTH"] = 200
    page = upload(client, "timetable.ics")
    assert "That file is too large." in page
    assert listed(client) == []


def test_message_is_shown_only_once(client: FlaskClient) -> None:
    upload(client, "timetable.ics")
    html = client.get("/settings").get_data(as_text=True)
    assert "Imported 3 events" not in html
