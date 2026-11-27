from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

from app.db import get_db
from app.integrations.google_calendar import GoogleCalendarError
from app.services import google_sync
from app.services.events import CATEGORIES, InvalidEvent
from app.services.imports import import_ics

bp = Blueprint("settings", __name__)

_STATE_KEY = "google_oauth_state"
_VERIFIER_KEY = "google_code_verifier"


def _secrets_path() -> str:
    return current_app.config["GOOGLE_CLIENT_SECRETS_FILE"]


def _token_path() -> str:
    return current_app.config["GOOGLE_TOKEN_FILE"]


def _callback_url() -> str:
    return url_for("settings.google_callback", _external=True)


def _back() -> Response:
    return redirect(url_for("settings.index"))


@bp.get("/settings")
def index() -> str:
    return render_template(
        "settings.html",
        categories=CATEGORIES,
        google_configured=google_sync.is_configured(_secrets_path()),
        google_connected=google_sync.is_connected(_token_path()),
    )


@bp.post("/settings/import-ics")
def import_ics_file() -> Response:
    upload = request.files.get("ics_file")
    data = upload.read() if upload else b""
    filename = upload.filename if upload else ""
    try:
        summary = import_ics(get_db(), data, request.form.get("category", ""))
    except InvalidEvent as error:
        flash(str(error), "error")
    else:
        flash(summary.describe(filename), "success")
    return _back()


@bp.errorhandler(RequestEntityTooLarge)
def _too_large(_error: RequestEntityTooLarge) -> Response:
    flash("That file is too large. The limit is 2 MB.", "error")
    return _back()


@bp.post("/settings/google/connect")
def google_connect() -> Response:
    try:
        url, state, verifier = google_sync.start_connect(
            _secrets_path(), _callback_url()
        )
    except GoogleCalendarError as error:
        flash(str(error), "error")
        return _back()
    session[_STATE_KEY] = state
    session[_VERIFIER_KEY] = verifier
    return redirect(url)


@bp.get("/settings/google/callback")
def google_callback() -> Response:
    state = session.pop(_STATE_KEY, None)
    verifier = session.pop(_VERIFIER_KEY, None)
    if request.args.get("error"):
        flash(
            "Google Calendar wasn't connected because access wasn't granted.", "error"
        )
    elif not state or not verifier or request.args.get("state") != state:
        # Protects against forged callbacks and stale sign-in links.
        flash("That sign-in link is invalid or has expired. Please try again.", "error")
    else:
        try:
            google_sync.finish_connect(
                _secrets_path(),
                _token_path(),
                _callback_url(),
                state,
                verifier,
                request.url,
            )
        except GoogleCalendarError as error:
            flash(str(error), "error")
        else:
            flash(
                "Connected to Google Calendar. Choose a category and select "
                "Sync now to copy your events.",
                "success",
            )
    return _back()


@bp.post("/settings/google/sync")
def google_sync_now() -> Response:
    try:
        summary = google_sync.sync_now(
            get_db(), _token_path(), request.form.get("category", "")
        )
    except (GoogleCalendarError, InvalidEvent) as error:
        flash(str(error), "error")
    else:
        flash(summary.describe(), "success")
    return _back()


@bp.post("/settings/google/disconnect")
def google_disconnect() -> Response:
    google_sync.disconnect(_token_path())
    flash(
        "Disconnected from Google Calendar. Events already synced stay in BusyBee.",
        "success",
    )
    return _back()
