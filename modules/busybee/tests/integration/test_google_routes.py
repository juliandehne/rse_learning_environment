import json
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from googleapiclient.errors import HttpError

from app import models
from app.integrations import google_calendar
from app.services import google_sync

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent.parent / "fixtures"
WEEK_1 = "/api/events?start=2026-11-30&end=2026-12-07"
TODAY = date(2026, 11, 30)
CALLBACK = "http://localhost/settings/google/callback"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_sync, "_today", lambda tz: TODAY)


def google_reply() -> dict:
    return json.loads((FIXTURES / "google_events.json").read_text())


def fake_service(*replies: object) -> MagicMock:
    """A mocked Calendar API whose events().list().execute() returns `replies`."""
    service = MagicMock()
    service.events.return_value.list.return_value.execute.side_effect = list(replies)
    return service


@pytest.fixture
def configured(app: Flask) -> Path:
    path = Path(app.config["GOOGLE_CLIENT_SECRETS_FILE"])
    path.write_text("{}")  # contents unused: sign-in is mocked
    return path


@pytest.fixture
def connected(app: Flask, configured: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    token = Path(app.config["GOOGLE_TOKEN_FILE"])
    token.write_text("{}")
    monkeypatch.setattr(google_calendar, "load_credentials", lambda path: "creds")
    return token


def use_service(monkeypatch: pytest.MonkeyPatch, service: MagicMock) -> None:
    monkeypatch.setattr(google_calendar, "build_service", lambda creds: service)


def post(client: FlaskClient, url: str, **form: str) -> str:
    response = client.post(url, data=form, follow_redirects=True)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def sync(client: FlaskClient, category: str = "personal") -> str:
    return post(client, "/settings/google/sync", category=category)


def listed(client: FlaskClient, url: str = WEEK_1) -> list[dict]:
    return client.get(url).get_json()


# ---- Settings page states ------------------------------------------------


def test_page_explains_setup_when_not_configured(client: FlaskClient) -> None:
    html = client.get("/settings").get_data(as_text=True)
    assert "Google sign-in isn't set up yet" in html
    assert "Connect Google Calendar" not in html


def test_page_offers_connect_when_configured(
    client: FlaskClient, configured: Path
) -> None:
    html = client.get("/settings").get_data(as_text=True)
    assert "Connect Google Calendar</button>" in html
    assert "Sync now" not in html


def test_page_offers_sync_and_disconnect_when_connected(
    client: FlaskClient, connected: Path
) -> None:
    html = client.get("/settings").get_data(as_text=True)
    assert '<label for="google-category">' in html
    assert "Sync now</button>" in html
    assert "Disconnect Google Calendar</button>" in html


# ---- Connecting ----------------------------------------------------------


def test_connect_redirects_to_google_and_remembers_state(
    client: FlaskClient, configured: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fake_authorization_url(secrets: str, redirect_uri: str) -> tuple:
        calls.append((secrets, redirect_uri))
        return "https://accounts.google.com/fake", "state-1", "verifier-1"

    monkeypatch.setattr(google_calendar, "authorization_url", fake_authorization_url)
    response = client.post("/settings/google/connect")

    assert response.status_code == 302
    assert response.headers["Location"] == "https://accounts.google.com/fake"
    assert calls == [(str(configured), CALLBACK)]
    with client.session_transaction() as session:
        assert session["google_oauth_state"] == "state-1"
        assert session["google_code_verifier"] == "verifier-1"


def test_connect_without_client_secrets_shows_an_error(client: FlaskClient) -> None:
    page = post(client, "/settings/google/connect")
    assert "Error:" in page and "isn&#39;t set up" in page


def start_sign_in(client: FlaskClient) -> None:
    with client.session_transaction() as session:
        session["google_oauth_state"] = "state-1"
        session["google_code_verifier"] = "verifier-1"


def test_callback_saves_a_token(
    app: Flask, client: FlaskClient, configured: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exchanged = []

    def fake_exchange(*args: str) -> SimpleNamespace:
        exchanged.append(args)
        return SimpleNamespace(to_json=lambda: '{"token": "fake"}')

    monkeypatch.setattr(google_calendar, "exchange_code", fake_exchange)
    start_sign_in(client)
    response = client.get(
        "/settings/google/callback?state=state-1&code=abc", follow_redirects=True
    )

    assert "Connected to Google Calendar" in response.get_data(as_text=True)
    [(secrets, redirect_uri, state, verifier, url)] = exchanged
    assert (redirect_uri, state, verifier) == (CALLBACK, "state-1", "verifier-1")
    assert url.endswith("?state=state-1&code=abc")
    assert Path(app.config["GOOGLE_TOKEN_FILE"]).read_text() == '{"token": "fake"}'
    with client.session_transaction() as session:
        assert "google_oauth_state" not in session


@pytest.mark.parametrize(
    ("query", "signed_in", "message"),
    [
        ("?state=wrong&code=abc", True, "invalid or has expired"),
        ("?state=state-1&code=abc", False, "invalid or has expired"),
        ("?error=access_denied&state=state-1", True, "access wasn"),
    ],
)
def test_bad_callbacks_do_not_connect(
    app: Flask,
    client: FlaskClient,
    configured: Path,
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    signed_in: bool,
    message: str,
) -> None:
    monkeypatch.setattr(
        google_calendar, "exchange_code", lambda *a: pytest.fail("must not exchange")
    )
    if signed_in:
        start_sign_in(client)
    page = client.get(f"/settings/google/callback{query}", follow_redirects=True)
    assert message in page.get_data(as_text=True)
    assert not Path(app.config["GOOGLE_TOKEN_FILE"]).exists()


def test_disconnect_deletes_the_token(client: FlaskClient, connected: Path) -> None:
    page = post(client, "/settings/google/disconnect")
    assert "Disconnected from Google Calendar" in page
    assert not connected.exists()


# ---- Syncing -------------------------------------------------------------


def test_sync_copies_events_as_read_only(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = fake_service(google_reply())
    use_service(monkeypatch, service)

    page = sync(client, category="career")

    assert "Synced 4 events from Google Calendar (23 Nov 2026 to 25 Jan 2027)." in page
    assert "1 all-day event (not supported yet), 1 cancelled event" in page
    kwargs = service.events.return_value.list.call_args.kwargs
    assert (kwargs["timeMin"], kwargs["timeMax"]) == (
        "2026-11-23T00:00:00+00:00",
        "2027-01-26T00:00:00+00:00",
    )
    events = listed(client)
    assert [(e["title"], e["start"]) for e in events] == [
        ("Society committee meeting", "2026-12-01T09:00:00"),
        ("Dentist", "2026-12-02T15:00:00"),
        ("Untitled event", "2026-12-03T18:00:00"),
    ]
    assert {(e["source"], e["category"], e["read_only"]) for e in events} == {
        ("google", "career", True)
    }
    assert events[1]["notes"] == (
        "Location: Example Street Clinic\nFake fixture event for tests."
    )


def test_synced_events_cannot_be_changed_in_busybee(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_service(monkeypatch, fake_service(google_reply()))
    sync(client)
    event_id = listed(client)[0]["id"]
    response = client.put(f"/api/events/{event_id}", json={"title": "x"})
    assert response.status_code == 403
    assert client.delete(f"/api/events/{event_id}").status_code == 403


def test_resync_mirrors_changes_and_leaves_other_events_alone(
    app: Flask,
    client: FlaskClient,
    connected: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = google_reply()
    second = google_reply()
    second["items"] = [i for i in second["items"] if i["id"] != "fixture-dentist"]
    second["items"][0]["start"] = {"dateTime": "2026-12-01T13:00:00Z"}
    second["items"][0]["end"] = {"dateTime": "2026-12-01T14:00:00Z"}
    use_service(monkeypatch, fake_service(first, second))

    client.post(
        "/api/events",
        json={
            "title": "My own plan",
            "category": "personal",
            "start": "2026-12-02T15:00",
            "end": "2026-12-02T16:00",
        },
    )
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    models.insert_events(
        conn,
        [
            {
                "title": "Old Google event outside the window",
                "start": datetime(2026, 10, 1, 9, tzinfo=UTC),
                "end": datetime(2026, 10, 1, 10, tzinfo=UTC),
                "category": "personal",
                "notes": "",
            }
        ],
        "google",
    )
    conn.close()

    sync(client)
    sync(client)

    assert [(e["title"], e["start"], e["source"]) for e in listed(client)] == [
        ("Society committee meeting", "2026-12-01T13:00:00", "google"),
        ("My own plan", "2026-12-02T15:00:00", "local"),
        ("Untitled event", "2026-12-03T18:00:00", "google"),
    ]
    october = listed(client, "/api/events?start=2026-09-28&end=2026-10-05")
    assert [e["title"] for e in october] == ["Old Google event outside the window"]


def test_google_error_shows_a_message_and_keeps_existing_events(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failure = HttpError(resp=SimpleNamespace(status=503, reason="x"), content=b"")
    use_service(monkeypatch, fake_service(google_reply(), failure))
    sync(client)

    page = sync(client)

    assert 'role="alert"' in page
    assert "Couldn&#39;t reach Google Calendar" in page
    assert len(listed(client)) == 3


def test_sync_when_token_is_unusable_asks_to_reconnect(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(google_calendar, "load_credentials", lambda path: None)
    page = sync(client)
    assert "isn&#39;t connected to Google Calendar" in page


def test_sync_needs_a_valid_category(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_service(monkeypatch, fake_service(google_reply()))
    page = sync(client, category="meeting")
    assert "Please choose a category" in page
    assert listed(client) == []


def test_synced_events_feed_the_week_summary(
    client: FlaskClient, connected: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_service(monkeypatch, fake_service(google_reply()))
    sync(client)
    summary = client.get("/api/summary?date=2026-12-01").get_json()
    tuesday = [s for s in summary["free_slots"] if s["start"].startswith("2026-12-01")]
    assert [(s["start"], s["end"]) for s in tuesday] == [
        ("2026-12-01T08:00:00", "2026-12-01T08:45:00"),
        ("2026-12-01T09:45:00", "2026-12-01T22:00:00"),
    ]
