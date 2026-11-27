from datetime import date

from flask import Blueprint, Response, jsonify, request

from app.db import get_db
from app.services import events as events_service
from app.services.events import EventError, EventNotFound, InvalidEvent, ReadOnlyEvent
from app.services.summary import load_week_summary

bp = Blueprint("api", __name__, url_prefix="/api")

_ERROR_STATUS = {InvalidEvent: 400, EventNotFound: 404, ReadOnlyEvent: 403}


@bp.errorhandler(EventError)
def _event_error(error: EventError) -> tuple[Response, int]:
    return jsonify(error=str(error)), _ERROR_STATUS.get(type(error), 400)


def _day_arg(name: str) -> date:
    try:
        return date.fromisoformat(request.args.get(name, ""))
    except ValueError as error:
        raise InvalidEvent(f"'{name}' must be a date like 2026-12-01.") from error


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise InvalidEvent("Expected a JSON object.")
    return data


@bp.get("/events")
def list_events() -> Response:
    """Events overlapping `start` (inclusive) to `end` (exclusive) local days."""
    start, end = _day_arg("start"), _day_arg("end")
    found = events_service.list_events_between(get_db(), start, end)
    return jsonify([events_service.event_to_dict(event) for event in found])


@bp.post("/events")
def create_event() -> tuple[Response, int]:
    event = events_service.create_event(get_db(), _json_body())
    return jsonify(events_service.event_to_dict(event)), 201


@bp.put("/events/<int:event_id>")
def update_event(event_id: int) -> Response:
    event = events_service.update_event(get_db(), event_id, _json_body())
    return jsonify(events_service.event_to_dict(event))


@bp.delete("/events/<int:event_id>")
def delete_event(event_id: int) -> tuple[str, int]:
    events_service.delete_event(get_db(), event_id)
    return "", 204


@bp.get("/summary")
def summary() -> Response:
    """Free slots, conflicts and overload for the week containing `date`."""
    return jsonify(load_week_summary(get_db(), _day_arg("date")))
