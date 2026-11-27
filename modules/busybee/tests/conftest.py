from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app import create_app
from app.integrations import google_calendar
from app.llm import client as llm_client


def _blocked(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("Tests must never call real Google or Gemini APIs.")


@pytest.fixture(autouse=True)
def no_real_google(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any test reaches Google or Gemini; tests mock them."""
    monkeypatch.setattr(google_calendar, "build", _blocked)
    monkeypatch.setattr(google_calendar, "Request", _blocked)
    monkeypatch.setattr(google_calendar.Flow, "fetch_token", _blocked)
    monkeypatch.setattr(llm_client.genai, "Client", _blocked)  # Gemini


@pytest.fixture
def app(tmp_path: Path) -> Flask:
    # Fresh files per test, never the real database or Google token.
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "test.sqlite3"),
            "GOOGLE_CLIENT_SECRETS_FILE": str(tmp_path / "credentials.json"),
            "GOOGLE_TOKEN_FILE": str(tmp_path / "token.json"),
        }
    )


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()
