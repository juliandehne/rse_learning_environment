import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError

from app.integrations import google_calendar
from app.integrations.common import ALL_DAY, CANCELLED, NO_DURATION, UNTITLED
from app.integrations.google_calendar import GoogleCalendarError

pytestmark = pytest.mark.unit

START = datetime(2026, 11, 23, tzinfo=UTC)
END = datetime(2027, 1, 26, tzinfo=UTC)


def item(**overrides: object) -> dict:
    data = {
        "status": "confirmed",
        "summary": "Seminar",
        "start": {"dateTime": "2026-12-01T10:00:00Z"},
        "end": {"dateTime": "2026-12-01T11:00:00Z"},
    }
    return {**data, **overrides}


def http_error(status: int) -> HttpError:
    return HttpError(resp=SimpleNamespace(status=status, reason="x"), content=b"")


def fake_credentials(expiry: datetime) -> Credentials:
    return Credentials(
        token="fake-access-token",
        refresh_token="fake-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="fake-client-id",
        client_secret="fake-client-secret",
        scopes=google_calendar.SCOPES,
        expiry=expiry.replace(tzinfo=None),  # google-auth uses naive UTC
    )


def test_scope_is_calendar_events_only() -> None:
    assert google_calendar.SCOPES == ["https://www.googleapis.com/auth/calendar.events"]


# ---- Converting events ----------------------------------------------------


def test_timed_event_is_converted() -> None:
    event = google_calendar.to_external_event(
        item(location="Room 1", description="Bring notes")
    )
    assert event.title == "Seminar"
    assert event.start == datetime(2026, 12, 1, 10, tzinfo=UTC)
    assert event.end == datetime(2026, 12, 1, 11, tzinfo=UTC)
    assert event.notes == "Location: Room 1\nBring notes"


def test_offsets_are_kept() -> None:
    event = google_calendar.to_external_event(
        item(
            start={"dateTime": "2026-07-01T10:00:00+01:00"},
            end={"dateTime": "2026-07-01T11:00:00+01:00"},
        )
    )
    assert event.start.astimezone(UTC) == datetime(2026, 7, 1, 9, tzinfo=UTC)


def test_missing_title_gets_a_placeholder() -> None:
    data = item()
    del data["summary"]
    assert google_calendar.to_external_event(data).title == UNTITLED


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}, ALL_DAY),
        ({"status": "cancelled"}, CANCELLED),
        ({"end": {"dateTime": "2026-12-01T10:00:00Z"}}, NO_DURATION),
        ({"end": {"dateTime": "2026-12-01T09:00:00Z"}}, NO_DURATION),
    ],
)
def test_unsupported_events_return_a_reason(overrides: dict, reason: str) -> None:
    assert google_calendar.to_external_event(item(**overrides)) == reason


# ---- Reading --------------------------------------------------------------


def test_list_events_reads_every_page_and_counts_skips() -> None:
    service = MagicMock()
    service.events().list().execute.side_effect = [
        {"items": [item(), item(status="cancelled")], "nextPageToken": "page-2"},
        {"items": [item(summary="Lab")]},
    ]
    service.events().list.reset_mock()

    result = google_calendar.list_events(service, START, END)

    assert [e.title for e in result.events] == ["Seminar", "Lab"]
    assert result.skipped == {CANCELLED: 1}
    calls = service.events().list.call_args_list
    assert [c.kwargs["pageToken"] for c in calls] == [None, "page-2"]
    assert calls[0].kwargs == {
        "calendarId": "primary",
        "timeMin": "2026-11-23T00:00:00+00:00",
        "timeMax": "2027-01-26T00:00:00+00:00",
        "singleEvents": True,
        "orderBy": "startTime",
        "maxResults": 250,
        "pageToken": None,
    }


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (http_error(401), "refused access"),
        (http_error(403), "refused access"),
        (http_error(500), "Couldn't reach"),
        (OSError("network down"), "Couldn't reach"),
        (RefreshError("revoked"), "refused access"),
    ],
)
def test_list_events_errors_become_friendly(error: Exception, message: str) -> None:
    service = MagicMock()
    service.events().list().execute.side_effect = error
    with pytest.raises(GoogleCalendarError, match=message):
        google_calendar.list_events(service, START, END)


# ---- Writing --------------------------------------------------------------


def test_create_event_sends_utc_times_and_returns_the_id() -> None:
    service = MagicMock()
    service.events().insert().execute.return_value = {"id": "new-id"}
    start = datetime(2026, 12, 1, 10, tzinfo=UTC)
    event_id = google_calendar.create_event(
        service, "Revise", start, start + timedelta(hours=2), "Chapter 3"
    )
    assert event_id == "new-id"
    service.events().insert.assert_called_with(
        calendarId="primary",
        body={
            "summary": "Revise",
            "description": "Chapter 3",
            "start": {"dateTime": "2026-12-01T10:00:00+00:00"},
            "end": {"dateTime": "2026-12-01T12:00:00+00:00"},
        },
    )


def test_update_event_patches_the_given_event() -> None:
    service = MagicMock()
    start = datetime(2026, 12, 1, 14, tzinfo=UTC)
    google_calendar.update_event(
        service, "abc", "Moved", start, start + timedelta(hours=1)
    )
    kwargs = service.events().patch.call_args.kwargs
    assert kwargs["eventId"] == "abc"
    assert kwargs["body"]["start"] == {"dateTime": "2026-12-01T14:00:00+00:00"}


def test_delete_event_deletes_the_given_event() -> None:
    service = MagicMock()
    google_calendar.delete_event(service, "abc")
    service.events().delete.assert_called_with(calendarId="primary", eventId="abc")


def test_writing_a_missing_event_says_so() -> None:
    service = MagicMock()
    service.events().delete().execute.side_effect = http_error(404)
    with pytest.raises(GoogleCalendarError, match="no longer exists"):
        google_calendar.delete_event(service, "gone")


# ---- Connecting -----------------------------------------------------------


class FakeFlow:
    instances: list["FakeFlow"] = []

    def __init__(self, path: str, **kwargs: object) -> None:
        self.path, self.kwargs = path, kwargs
        self.code_verifier = "generated-verifier"
        self.credentials = "fake-credentials"
        self.fetched_with: str | None = None
        FakeFlow.instances.append(self)

    @classmethod
    def from_client_secrets_file(cls, path: str, **kwargs: object) -> "FakeFlow":
        return cls(path, **kwargs)

    def authorization_url(self, **kwargs: object) -> tuple[str, str]:
        self.url_kwargs = kwargs
        return "https://accounts.google.com/fake-auth", "fake-state"

    def fetch_token(self, authorization_response: str) -> None:
        self.fetched_with = authorization_response


@pytest.fixture
def fake_flow(monkeypatch: pytest.MonkeyPatch) -> type[FakeFlow]:
    FakeFlow.instances = []
    monkeypatch.setattr(google_calendar, "Flow", FakeFlow)
    return FakeFlow


def test_authorization_url_asks_for_offline_calendar_events_access(
    fake_flow: type[FakeFlow],
) -> None:
    url, state, verifier = google_calendar.authorization_url(
        "credentials.json", "http://127.0.0.1:5000/settings/google/callback"
    )
    assert (url, state, verifier) == (
        "https://accounts.google.com/fake-auth",
        "fake-state",
        "generated-verifier",
    )
    [flow] = fake_flow.instances
    assert flow.kwargs["scopes"] == google_calendar.SCOPES
    assert flow.url_kwargs == {"access_type": "offline", "prompt": "consent"}


def test_missing_client_secrets_file_is_a_friendly_error(tmp_path: Path) -> None:
    with pytest.raises(GoogleCalendarError, match="isn't set up"):
        google_calendar.authorization_url(str(tmp_path / "nope.json"), "http://x")


def test_exchange_code_uses_state_and_verifier(fake_flow: type[FakeFlow]) -> None:
    callback = "http://127.0.0.1:5000/settings/google/callback?code=c&state=s"
    credentials = google_calendar.exchange_code(
        "credentials.json",
        "http://127.0.0.1:5000/settings/google/callback",
        "s",
        "saved-verifier",
        callback,
    )
    [flow] = fake_flow.instances
    assert credentials == "fake-credentials"
    assert flow.kwargs["state"] == "s"
    assert flow.code_verifier == "saved-verifier"
    assert flow.fetched_with == callback


def test_failed_exchange_is_a_friendly_error(
    fake_flow: type[FakeFlow], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeFlow, "fetch_token", lambda self, **kw: 1 / 0)
    with pytest.raises(GoogleCalendarError, match="didn't complete"):
        google_calendar.exchange_code("c.json", "http://x", "s", "v", "http://x?code=c")


# ---- Token storage --------------------------------------------------------


def test_saved_token_is_private_and_loads_back(tmp_path: Path) -> None:
    path = tmp_path / "instance" / "token.json"
    google_calendar.save_credentials(
        fake_credentials(datetime.now(UTC) + timedelta(hours=1)), str(path)
    )
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    loaded = google_calendar.load_credentials(str(path))
    assert loaded is not None and loaded.token == "fake-access-token"


def test_expired_token_is_refreshed_and_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "token.json"
    google_calendar.save_credentials(
        fake_credentials(datetime.now(UTC) - timedelta(hours=1)), str(path)
    )

    def fake_refresh(self: Credentials, _request: object) -> None:
        self.token = "refreshed-token"
        self.expiry = (datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None)

    monkeypatch.setattr(google_calendar, "Request", lambda: object())
    monkeypatch.setattr(Credentials, "refresh", fake_refresh)

    loaded = google_calendar.load_credentials(str(path))
    assert loaded is not None and loaded.token == "refreshed-token"
    assert "refreshed-token" in path.read_text()


def test_revoked_token_means_not_connected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "token.json"
    google_calendar.save_credentials(
        fake_credentials(datetime.now(UTC) - timedelta(hours=1)), str(path)
    )

    def revoked(self: Credentials, _request: object) -> None:
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(google_calendar, "Request", lambda: object())
    monkeypatch.setattr(Credentials, "refresh", revoked)
    assert google_calendar.load_credentials(str(path)) is None


@pytest.mark.parametrize("content", [None, "not json", "{}"])
def test_missing_or_corrupt_token_means_not_connected(
    tmp_path: Path, content: str | None
) -> None:
    path = tmp_path / "token.json"
    if content is not None:
        path.write_text(content)
    assert google_calendar.load_credentials(str(path)) is None


def test_forget_credentials_deletes_the_token(tmp_path: Path) -> None:
    path = tmp_path / "token.json"
    path.write_text("{}")
    google_calendar.forget_credentials(str(path))
    google_calendar.forget_credentials(str(path))  # already gone: no error
    assert not path.exists()


def test_build_service_disables_the_discovery_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = MagicMock()
    monkeypatch.setattr(google_calendar, "build", built)
    google_calendar.build_service("creds")
    built.assert_called_once_with(
        "calendar", "v3", credentials="creds", cache_discovery=False
    )
