import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app import models
from app.llm import client as llm_client
from app.services import assistant
from app.services.assistant import ProposalStore
from app.services.timeutils import LONDON

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 30, 9, tzinfo=LONDON)  # Monday morning
WEEK = "/api/events?start=2026-11-30&end=2026-12-07"


class FakeLLM:
    """Replaces app.llm.client.complete_json; never calls Gemini."""

    def __init__(self) -> None:
        self.replies: list[object] = []
        self.prompts: list[str] = []

    def __call__(self, system: str, prompt: str, schema: dict) -> str:
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    fake = FakeLLM()
    monkeypatch.setattr(llm_client, "complete_json", fake)
    monkeypatch.setattr(assistant, "_now", lambda tz: NOW)
    return fake


def add_event(client: FlaskClient, title: str, start: str, end: str) -> int:
    response = client.post(
        "/api/events",
        json={"title": title, "category": "work", "start": start, "end": end},
    )
    assert response.status_code == 201
    return response.get_json()["id"]


def titles(client: FlaskClient) -> list[str]:
    return [e["title"] for e in client.get(WEEK).get_json()]


def ask(client: FlaskClient, message: str = "please help") -> dict:
    response = client.post("/assistant/ask", json={"message": message})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def confirm(client: FlaskClient, proposal_id: str) -> tuple[int, dict]:
    response = client.post(f"/assistant/confirm/{proposal_id}")
    return response.status_code, response.get_json()


# ---- Delete is rejected unless the user confirms -------------------------------


def test_delete_action_is_rejected_without_confirmation(
    client: FlaskClient, llm: FakeLLM
) -> None:
    event_id = add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete", "event": {"id": event_id}, "reason": "OK"})

    data = ask(client, "delete my bar shift")

    # The LLM's delete is only a proposal: nothing has been deleted.
    proposal = data["proposal"]
    assert proposal["action"] == "delete"
    assert proposal["description"] == "Delete “Bar shift” on Tue 1 Dec, 18:00–22:00."
    assert titles(client) == ["Bar shift"]

    # Without the real proposal id, nothing can be confirmed.
    status, body = confirm(client, "made-up-id")
    assert status == 404 and "Nothing was changed" in body["error"]
    assert titles(client) == ["Bar shift"]

    # Cancelling discards the proposal, so it can never be confirmed afterwards.
    assert client.post(f"/assistant/cancel/{proposal['id']}").status_code == 204
    status, _ = confirm(client, proposal["id"])
    assert status == 404
    assert titles(client) == ["Bar shift"]


def test_delete_happens_only_on_confirm_and_only_once(
    client: FlaskClient, llm: FakeLLM
) -> None:
    event_id = add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete", "event": {"id": event_id}, "reason": ""})
    proposal = ask(client)["proposal"]

    status, body = confirm(client, proposal["id"])
    assert (status, body["message"]) == (200, "Deleted “Bar shift”.")
    assert titles(client) == []

    status, _ = confirm(client, proposal["id"])
    assert status == 404


def test_expired_delete_proposal_is_rejected(
    app: Flask, client: FlaskClient, llm: FakeLLM
) -> None:
    clock = {"now": datetime(2026, 11, 30, 9, tzinfo=UTC)}
    app.extensions["assistant_proposals"] = ProposalStore(lambda: clock["now"])
    event_id = add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete", "event": {"id": event_id}, "reason": ""})
    proposal = ask(client)["proposal"]

    clock["now"] += timedelta(minutes=10)
    status, body = confirm(client, proposal["id"])

    assert status == 404 and "expired" in body["error"]
    assert titles(client) == ["Bar shift"]


@pytest.mark.parametrize("event", [{"id": 999}, {}])
def test_delete_of_a_missing_or_unclear_event_asks_which_one(
    client: FlaskClient, llm: FakeLLM, event: dict
) -> None:
    add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete", "event": event, "reason": ""})
    data = ask(client)
    assert data["proposal"] is None
    assert "Which one" in data["reply"]
    assert titles(client) == ["Bar shift"]


def test_ambiguous_request_gets_a_question_not_a_proposal(
    client: FlaskClient, llm: FakeLLM
) -> None:
    add_event(client, "Team meeting", "2026-12-01T10:00", "2026-12-01T11:00")
    add_event(client, "Club meeting", "2026-12-02T10:00", "2026-12-02T11:00")
    llm.replies.append(
        {"action": "none", "reason": "You have two meetings. Which one?"}
    )
    data = ask(client, "delete my meeting")
    assert data == {"reply": "You have two meetings. Which one?", "proposal": None}
    assert len(titles(client)) == 2


def test_delete_of_a_read_only_event_is_refused(
    app: Flask, client: FlaskClient, llm: FakeLLM
) -> None:
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    models.insert_events(
        conn,
        [
            {
                "title": "Synced dentist",
                "start": datetime(2026, 12, 2, 15, tzinfo=UTC),
                "end": datetime(2026, 12, 2, 16, tzinfo=UTC),
                "category": "personal",
                "notes": "",
            }
        ],
        "google",
    )
    event_id = conn.execute("SELECT id FROM events").fetchone()[0]
    conn.close()
    llm.replies.append({"action": "delete", "event": {"id": event_id}, "reason": ""})

    data = ask(client)

    assert data["proposal"] is None
    assert "synced from Google Calendar" in data["reply"]
    assert titles(client) == ["Synced dentist"]


def test_disallowed_action_is_rejected_and_nothing_changes(
    client: FlaskClient, llm: FakeLLM
) -> None:
    add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete_all", "event": {}, "reason": "Cleared!"})
    response = client.post("/assistant/ask", json={"message": "clear my week"})
    assert response.status_code == 502
    assert "doesn't allow" in response.get_json()["error"]
    assert titles(client) == ["Bar shift"]


def test_delete_is_refused_if_the_event_changed_after_the_proposal(
    client: FlaskClient, llm: FakeLLM
) -> None:
    event_id = add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append({"action": "delete", "event": {"id": event_id}, "reason": ""})
    proposal = ask(client)["proposal"]
    client.put(
        f"/api/events/{event_id}",
        json={
            "title": "Bar shift",
            "category": "work",
            "start": "2026-12-01T19:00",
            "end": "2026-12-01T23:00",
        },
    )
    status, body = confirm(client, proposal["id"])
    assert status == 409 and "changed after the suggestion" in body["error"]
    assert titles(client) == ["Bar shift"]


# ---- Create and move -----------------------------------------------------------


def test_create_is_saved_only_after_confirm(client: FlaskClient, llm: FakeLLM) -> None:
    llm.replies.append(
        {
            "action": "create",
            "event": {
                "title": "Revise algorithms",
                "category": "coursework",
                "start": "2026-12-03T10:00",
                "end": "2026-12-03T12:00",
                "notes": "",
            },
            "reason": "Thursday morning is your earliest free slot.",
        }
    )
    data = ask(client, "find 2 hours to revise before Friday")
    assert data["proposal"]["description"] == (
        "Add “Revise algorithms” (Coursework) on Thu 3 Dec, 10:00–12:00."
    )
    assert titles(client) == []

    status, body = confirm(client, data["proposal"]["id"])
    assert (status, body["message"]) == (200, "Added “Revise algorithms”.")
    assert titles(client) == ["Revise algorithms"]


def test_create_that_would_double_book_is_not_proposed(
    client: FlaskClient, llm: FakeLLM
) -> None:
    add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append(
        {
            "action": "create",
            "event": {
                "title": "Gym",
                "category": "personal",
                "start": "2026-12-01T21:00",
                "end": "2026-12-01T22:30",
            },
            "reason": "",
        }
    )
    data = ask(client)
    assert data["proposal"] is None
    assert "clashes with “Bar shift”" in data["reply"]


def test_move_shows_old_and_new_times_and_applies_on_confirm(
    client: FlaskClient, llm: FakeLLM
) -> None:
    event_id = add_event(client, "Bar shift", "2026-12-01T18:00", "2026-12-01T22:00")
    llm.replies.append(
        {
            "action": "move",
            "event": {
                "id": event_id,
                "start": "2026-12-02T18:00",
                "end": "2026-12-02T22:00",
            },
            "reason": "",
        }
    )
    proposal = ask(client)["proposal"]
    assert proposal["description"] == (
        "Move “Bar shift” from Tue 1 Dec, 18:00–22:00 to Wed 2 Dec, 18:00–22:00."
    )
    assert client.get(WEEK).get_json()[0]["start"] == "2026-12-01T18:00:00"

    status, _ = confirm(client, proposal["id"])
    assert status == 200
    assert client.get(WEEK).get_json()[0]["start"] == "2026-12-02T18:00:00"


# ---- What the LLM is told, and failures ---------------------------------------------


def test_llm_gets_event_ids_and_python_computed_free_slots(
    client: FlaskClient, llm: FakeLLM
) -> None:
    event_id = add_event(client, "Bar shift", "2026-11-30T18:00", "2026-11-30T22:00")
    llm.replies.append({"action": "none", "reason": "OK"})
    ask(client, "when am I free today?")
    [prompt] = llm.prompts
    assert f'- id {event_id}: "Bar shift", work' in prompt
    # 09:00 (now) until 17:45 (buffer before the shift), computed in Python.
    assert "- 2026-11-30T09:00 to 2026-11-30T17:45 (525 min)" in prompt
    assert prompt.endswith('"when am I free today?"')


@pytest.mark.parametrize(
    "reply",
    [
        llm_client.LLMError("The assistant couldn't be reached. Please try again."),
        "this is not json",
    ],
)
def test_llm_failure_is_a_friendly_error_and_the_page_keeps_working(
    client: FlaskClient, llm: FakeLLM, reply: object
) -> None:
    llm.replies.append(reply)
    response = client.post("/assistant/ask", json={"message": "hi"})
    assert response.status_code == 502
    assert response.get_json()["error"]
    assert client.get("/").status_code == 200
    assert client.get(WEEK).status_code == 200


@pytest.mark.parametrize("body", [{}, {"message": ""}, {"message": "x" * 1001}, []])
def test_invalid_requests_are_rejected_before_calling_the_llm(
    client: FlaskClient, llm: FakeLLM, body: object
) -> None:
    response = client.post("/assistant/ask", json=body)
    assert response.status_code == 400
    assert llm.prompts == []
