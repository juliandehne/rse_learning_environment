"""Google Calendar access. The only module that talks to Google.

The write functions (`create_event`, `update_event`, `delete_event`) change the
user's real calendar. Call them only after the user has explicitly confirmed
that exact change in the UI.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httplib2
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.integrations.common import (
    ALL_DAY,
    CANCELLED,
    NO_DURATION,
    UNTITLED,
    ExternalEvent,
    FetchResult,
    join_notes,
)

# Read/write events only. Never widen this (see AGENTS.md).
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
CALENDAR_ID = "primary"
PAGE_SIZE = 250

_NETWORK_ERRORS = (HttpError, GoogleAuthError, httplib2.HttpLib2Error, OSError)


class GoogleCalendarError(Exception):
    """A Google Calendar problem with a message that is safe to show the user."""


# ---- Connecting (OAuth) -------------------------------------------------


def _flow(secrets_path: str, redirect_uri: str, **kwargs: Any) -> Flow:
    try:
        return Flow.from_client_secrets_file(
            secrets_path, scopes=SCOPES, redirect_uri=redirect_uri, **kwargs
        )
    except (OSError, ValueError) as error:
        raise GoogleCalendarError(
            "Google sign-in isn't set up: the client secrets file is missing "
            "or invalid."
        ) from error


def authorization_url(secrets_path: str, redirect_uri: str) -> tuple[str, str, str]:
    """Start sign-in. Returns (url to send the user to, state, PKCE verifier).

    Keep `state` and the verifier until the callback; both are needed there.
    """
    flow = _flow(secrets_path, redirect_uri)
    # prompt=consent makes Google return a refresh token every time.
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    return url, state, flow.code_verifier


def exchange_code(
    secrets_path: str,
    redirect_uri: str,
    state: str,
    code_verifier: str,
    authorization_response: str,
) -> Credentials:
    """Finish sign-in using the full callback URL Google redirected to."""
    if redirect_uri.startswith(("http://127.0.0.1", "http://localhost")):
        # oauthlib insists on https; allow plain http only for local development.
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    flow = _flow(secrets_path, redirect_uri, state=state)
    flow.code_verifier = code_verifier
    try:
        flow.fetch_token(authorization_response=authorization_response)
    except Exception as error:  # oauthlib raises many unrelated error types
        raise GoogleCalendarError(
            "Google sign-in didn't complete. Please try connecting again."
        ) from error
    return flow.credentials


def save_credentials(credentials: Credentials, token_path: str) -> None:
    """Store the token where only the current user can read it."""
    path = Path(token_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(credentials.to_json())


def load_credentials(token_path: str) -> Credentials | None:
    """Return usable credentials, refreshing them if needed, or None."""
    path = Path(token_path)
    if not path.exists():
        return None
    try:
        credentials = Credentials.from_authorized_user_file(str(path), SCOPES)
    except (ValueError, OSError):
        return None
    if credentials.valid:
        return credentials
    if credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except GoogleAuthError:
            return None  # revoked or expired for good: the user must reconnect
        save_credentials(credentials, token_path)
        return credentials
    return None


def forget_credentials(token_path: str) -> None:
    Path(token_path).unlink(missing_ok=True)


def build_service(credentials: Credentials) -> Any:
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


# ---- Reading --------------------------------------------------------------


def _rfc3339(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def to_external_event(item: dict[str, Any]) -> ExternalEvent | str:
    """Convert one Google event, or return the reason it can't be shown."""
    if item.get("status") == "cancelled":
        return CANCELLED
    start, end = item.get("start", {}), item.get("end", {})
    if "dateTime" not in start or "dateTime" not in end:
        return ALL_DAY
    start_time = datetime.fromisoformat(start["dateTime"])
    end_time = datetime.fromisoformat(end["dateTime"])
    if end_time <= start_time:
        return NO_DURATION
    return ExternalEvent(
        title=(item.get("summary") or "").strip() or UNTITLED,
        start=start_time,
        end=end_time,
        notes=join_notes(item.get("location") or "", item.get("description") or ""),
    )


def list_events(service: Any, time_min: datetime, time_max: datetime) -> FetchResult:
    """Read events overlapping time_min..time_max from the primary calendar.

    Google expands recurring events into single occurrences.
    """
    result = FetchResult()
    page_token = None
    try:
        while True:
            response = (
                service.events()
                .list(
                    calendarId=CALENDAR_ID,
                    timeMin=_rfc3339(time_min),
                    timeMax=_rfc3339(time_max),
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=PAGE_SIZE,
                    pageToken=page_token,
                )
                .execute()
            )
            for item in response.get("items", []):
                converted = to_external_event(item)
                if isinstance(converted, str):
                    result.skipped[converted] += 1
                else:
                    result.events.append(converted)
            page_token = response.get("nextPageToken")
            if not page_token:
                return result
    except _NETWORK_ERRORS as error:
        raise _friendly(error) from error


# ---- Writing (only after explicit user confirmation) ----------------------


def _body(title: str, start: datetime, end: datetime, notes: str) -> dict[str, Any]:
    return {
        "summary": title,
        "description": notes,
        "start": {"dateTime": _rfc3339(start)},
        "end": {"dateTime": _rfc3339(end)},
    }


def create_event(
    service: Any, title: str, start: datetime, end: datetime, notes: str = ""
) -> str:
    """Create an event and return its Google id."""
    try:
        created = (
            service.events()
            .insert(calendarId=CALENDAR_ID, body=_body(title, start, end, notes))
            .execute()
        )
    except _NETWORK_ERRORS as error:
        raise _friendly(error) from error
    return created["id"]


def update_event(
    service: Any,
    event_id: str,
    title: str,
    start: datetime,
    end: datetime,
    notes: str = "",
) -> None:
    try:
        service.events().patch(
            calendarId=CALENDAR_ID,
            eventId=event_id,
            body=_body(title, start, end, notes),
        ).execute()
    except _NETWORK_ERRORS as error:
        raise _friendly(error) from error


def delete_event(service: Any, event_id: str) -> None:
    try:
        service.events().delete(calendarId=CALENDAR_ID, eventId=event_id).execute()
    except _NETWORK_ERRORS as error:
        raise _friendly(error) from error


def _friendly(error: Exception) -> GoogleCalendarError:
    status = getattr(getattr(error, "resp", None), "status", None)
    if status in (401, 403) or isinstance(error, GoogleAuthError):
        return GoogleCalendarError(
            "Google Calendar refused access. Please disconnect and connect again."
        )
    if status == 404:
        return GoogleCalendarError("That event no longer exists in Google Calendar.")
    return GoogleCalendarError(
        "Couldn't reach Google Calendar. Check your connection and try again."
    )
