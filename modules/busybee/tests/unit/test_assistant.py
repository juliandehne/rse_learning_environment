import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.models import Event
from app.services.assistant import (
    AssistantFailed,
    Proposal,
    ProposalStore,
    ProposalUnavailable,
    build_prompt,
    parse_reply,
)

pytestmark = pytest.mark.unit

LONDON = ZoneInfo("Europe/London")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=LONDON)


def reply(**data: object) -> str:
    return json.dumps(data)


# ---- Rejecting replies -------------------------------------------------------


@pytest.mark.parametrize("text", ["not json", "[]", '"delete"', "null", ""])
def test_unreadable_replies_are_rejected(text: str) -> None:
    with pytest.raises(AssistantFailed, match="couldn't understand"):
        parse_reply(text)


@pytest.mark.parametrize(
    "action", ["update", "delete_all", "DELETE", "execute", None, 3]
)
def test_actions_outside_the_allowed_list_are_rejected(action: object) -> None:
    with pytest.raises(AssistantFailed, match="doesn't allow"):
        parse_reply(reply(action=action, event={"id": 1}, reason="x"))


def test_several_events_behind_one_proposal_are_rejected() -> None:
    text = reply(action="delete", event=[{"id": 1}, {"id": 2}], reason="x")
    with pytest.raises(AssistantFailed):
        parse_reply(text)


# ---- Accepting replies -----------------------------------------------------


def test_none_returns_the_reason_without_a_proposal() -> None:
    result = parse_reply(reply(action="none", reason="Which meeting do you mean?"))
    assert (result.message, result.proposal) == ("Which meeting do you mean?", None)


def test_create_becomes_a_proposal_in_london_time() -> None:
    result = parse_reply(
        reply(
            action="create",
            event={
                "title": "Revise algorithms",
                "category": "coursework",
                "start": "2026-12-03T10:00",
                "end": "2026-12-03T12:00",
            },
            reason="Thursday morning is free.",
        )
    )
    proposal = result.proposal
    assert proposal is not None and proposal.action == "create"
    assert (proposal.start, proposal.end) == (at(3, 10), at(3, 12))
    assert result.message == "Thursday morning is free."


@pytest.mark.parametrize(
    "event",
    [
        {
            "title": "",
            "category": "work",
            "start": "2026-12-03T10:00",
            "end": "2026-12-03T11:00",
        },
        {
            "title": "X",
            "category": "party",
            "start": "2026-12-03T10:00",
            "end": "2026-12-03T11:00",
        },
        {
            "title": "X",
            "category": "work",
            "start": "2026-12-03T10:00",
            "end": "2026-12-03T09:00",
        },
    ],
)
def test_invalid_create_becomes_an_explanation(event: dict) -> None:
    result = parse_reply(reply(action="create", event=event, reason=""))
    assert result.proposal is None
    assert result.message.startswith("I couldn't suggest that:")


def test_delete_becomes_a_proposal_for_that_id_only() -> None:
    result = parse_reply(reply(action="delete", event={"id": "12"}, reason="Done."))
    assert result.proposal is not None
    assert (result.proposal.action, result.proposal.event_id) == ("delete", 12)


@pytest.mark.parametrize("event", [{}, {"id": None}, {"id": "abc"}, {"id": True}])
def test_delete_without_a_clear_id_asks_which_event(event: dict) -> None:
    result = parse_reply(reply(action="delete", event=event, reason=""))
    assert result.proposal is None
    assert "Which one" in result.message


def test_move_needs_valid_new_times() -> None:
    result = parse_reply(
        reply(action="move", event={"id": 3, "start": "2026-12-03T10:00"}, reason="")
    )
    assert result.proposal is None


def test_each_proposal_gets_a_fresh_unguessable_id() -> None:
    text = reply(action="delete", event={"id": 1}, reason="")
    first, second = parse_reply(text).proposal, parse_reply(text).proposal
    assert first.id != second.id and len(first.id) >= 20


# ---- Describing proposals ---------------------------------------------------


def test_descriptions_say_exactly_what_will_happen() -> None:
    create = Proposal("a", "create", at(3, 10), at(3, 12), "Revise", "coursework")
    move = Proposal(
        "b",
        "move",
        at(4, 14),
        at(4, 15),
        "Shift",
        "work",
        old_start=at(3, 14),
        old_end=at(3, 15),
    )
    delete = Proposal("c", "delete", at(1, 18), at(1, 22), "Bar shift", "work")
    assert create.describe() == "Add “Revise” (Coursework) on Thu 3 Dec, 10:00–12:00."
    assert move.describe() == (
        "Move “Shift” from Thu 3 Dec, 14:00–15:00 to Fri 4 Dec, 14:00–15:00."
    )
    assert delete.describe() == "Delete “Bar shift” on Tue 1 Dec, 18:00–22:00."


# ---- Pending store -----------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def proposal(id: str = "p1") -> Proposal:
    return Proposal(id, "delete", at(1, 9), at(1, 10), "Lecture", "lecture", event_id=1)


def test_a_proposal_can_be_taken_only_once() -> None:
    store = ProposalStore(Clock())
    store.add(proposal())
    assert store.take("p1").id == "p1"
    with pytest.raises(ProposalUnavailable):
        store.take("p1")


def test_proposals_expire_after_ten_minutes() -> None:
    clock = Clock()
    store = ProposalStore(clock)
    store.add(proposal("fresh"))
    store.add(proposal("old"))
    clock.now += timedelta(minutes=9, seconds=59)
    assert store.take("fresh").id == "fresh"
    clock.now += timedelta(seconds=1)
    with pytest.raises(ProposalUnavailable, match="expired"):
        store.take("old")


def test_discarded_and_unknown_proposals_are_unavailable() -> None:
    store = ProposalStore(Clock())
    store.add(proposal())
    store.discard("p1")
    store.discard("never-existed")
    for proposal_id in ["p1", "never-existed"]:
        with pytest.raises(ProposalUnavailable):
            store.take(proposal_id)


# ---- Prompt -----------------------------------------------------------------


def test_prompt_gives_events_with_ids_and_python_computed_free_slots() -> None:
    events = [
        Event(7, "Algorithms", at(1, 10), at(1, 11), "lecture", "local", ""),
        Event(8, 'Shift "late"', at(1, 18), at(1, 22), "work", "google", ""),
    ]
    prompt = build_prompt(
        "Find 2 hours before Friday",
        at(1, 9),
        events,
        [(at(1, 11, 15), at(1, 17, 45))],
    )
    assert "NOW: Tuesday 2026-12-01T09:00" in prompt
    assert (
        '- id 7: "Algorithms", lecture, 2026-12-01T10:00 to 2026-12-01T11:00, editable'
        in prompt
    )
    assert '- id 8: "Shift \\"late\\"", work' in prompt
    assert "read-only (google)" in prompt
    assert "- 2026-12-01T11:15 to 2026-12-01T17:45 (390 min)" in prompt
    assert prompt.endswith('"Find 2 hours before Friday"')
