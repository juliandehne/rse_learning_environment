from flask import Blueprint, Response, current_app, jsonify, request

from app.db import get_db
from app.services import assistant
from app.services.assistant import (
    AssistantError,
    AssistantFailed,
    InvalidRequest,
    ProposalConflict,
    ProposalStore,
    ProposalUnavailable,
)

bp = Blueprint("assistant", __name__, url_prefix="/assistant")

_STATUS = {
    InvalidRequest: 400,
    ProposalUnavailable: 404,
    ProposalConflict: 409,
    AssistantFailed: 502,
}


def _store() -> ProposalStore:
    return current_app.extensions["assistant_proposals"]


@bp.errorhandler(AssistantError)
def _assistant_error(error: AssistantError) -> tuple[Response, int]:
    return jsonify(error=str(error)), _STATUS.get(type(error), 400)


@bp.post("/ask")
def ask() -> Response:
    """Return the assistant's reply and, if any, a proposal awaiting confirmation."""
    data = request.get_json(silent=True)
    message = data.get("message") if isinstance(data, dict) else None
    reply = assistant.ask(get_db(), _store(), message)
    proposal = reply.proposal.to_dict() if reply.proposal else None
    return jsonify(reply=reply.message, proposal=proposal)


@bp.post("/confirm/<proposal_id>")
def confirm(proposal_id: str) -> Response:
    """Apply a proposal. Only called when the user clicks Confirm."""
    return jsonify(message=assistant.confirm(get_db(), _store(), proposal_id))


@bp.post("/cancel/<proposal_id>")
def cancel(proposal_id: str) -> tuple[str, int]:
    assistant.cancel(_store(), proposal_id)
    return "", 204
