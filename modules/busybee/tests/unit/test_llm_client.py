from types import SimpleNamespace

import pytest
from google.genai import errors, types

from app.llm import client as llm_client
from app.llm.client import LLMError
from app.services.assistant import RESPONSE_SCHEMA

pytestmark = pytest.mark.unit


class FakeGemini:
    """Stands in for genai.Client; records the request and returns `reply`."""

    calls: list[dict] = []
    reply: object = SimpleNamespace(text='{"action": "none", "reason": "Hi"}')

    def __init__(self, **kwargs: object) -> None:
        FakeGemini.calls.append({"client": kwargs})
        self.models = self

    def generate_content(self, **kwargs: object) -> object:
        FakeGemini.calls[-1]["request"] = kwargs
        if isinstance(FakeGemini.reply, Exception):
            raise FakeGemini.reply
        return FakeGemini.reply


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch) -> type[FakeGemini]:
    FakeGemini.calls = []
    FakeGemini.reply = SimpleNamespace(text='{"action": "none", "reason": "Hi"}')
    monkeypatch.setattr(llm_client.genai, "Client", FakeGemini)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    return FakeGemini


def test_gemini_is_asked_for_json_with_the_schema(gemini: type[FakeGemini]) -> None:
    text = llm_client.complete_json("system text", "user text", {"type": "OBJECT"})
    assert text == '{"action": "none", "reason": "Hi"}'
    [call] = gemini.calls
    assert call["client"]["api_key"] == "fake-key"
    request = call["request"]
    assert request["model"] == "gemini-2.5-flash"
    assert request["contents"] == "user text"
    config = request["config"]
    assert config.system_instruction == "system text"
    assert config.response_mime_type == "application/json"


def test_model_can_be_changed_with_an_env_var(
    gemini: type[FakeGemini], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    llm_client.complete_json("s", "p", {})
    assert gemini.calls[0]["request"]["model"] == "gemini-test-model"


def test_missing_api_key_is_a_friendly_error(
    gemini: type[FakeGemini], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        llm_client.complete_json("s", "p", {})
    assert gemini.calls == []


@pytest.mark.parametrize(
    ("provider", "message"), [("groq", "Groq fallback"), ("other", "Unknown")]
)
def test_other_providers_are_not_available_yet(
    gemini: type[FakeGemini],
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    message: str,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", provider)
    with pytest.raises(LLMError, match=message):
        llm_client.complete_json("s", "p", {})


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), "rate limit"),
        (errors.ClientError(400, {"error": {"message": "bad"}}), "GEMINI_API_KEY"),
        (
            errors.ServerError(503, {"error": {"message": "down"}}),
            "couldn't be reached",
        ),
        (TimeoutError("slow"), "couldn't be reached"),
    ],
)
def test_provider_errors_become_friendly(
    gemini: type[FakeGemini], error: Exception, message: str
) -> None:
    gemini.reply = error
    with pytest.raises(LLMError, match=message):
        llm_client.complete_json("s", "p", {})


def test_empty_answer_is_an_error(gemini: type[FakeGemini]) -> None:
    gemini.reply = SimpleNamespace(text="")
    with pytest.raises(LLMError, match="empty"):
        llm_client.complete_json("s", "p", {})


def test_assistant_schema_is_accepted_by_the_gemini_sdk() -> None:
    config = types.GenerateContentConfig(response_schema=RESPONSE_SCHEMA)
    assert config.response_schema is not None
