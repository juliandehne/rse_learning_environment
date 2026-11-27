"""The single wrapper for LLM calls. Feature code never calls a provider SDK.

The provider is chosen by LLM_PROVIDER (default "gemini").
"""

import os
from typing import Any

from google import genai
from google.genai import errors, types

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
TIMEOUT_MS = 30_000


class LLMError(Exception):
    """The LLM couldn't answer. The message is safe to show the user."""


def complete_json(system: str, prompt: str, schema: dict[str, Any]) -> str:
    """Ask the configured LLM for a JSON reply matching `schema`; return raw text.

    Callers must still validate the reply: providers don't guarantee the schema.
    """
    provider = os.environ.get("LLM_PROVIDER", "gemini").strip().lower()
    if provider == "gemini":
        return _gemini(system, prompt, schema)
    if provider == "groq":
        raise LLMError("The Groq fallback isn't set up yet. Set LLM_PROVIDER=gemini.")
    raise LLMError(f"Unknown LLM_PROVIDER '{provider}'. Use 'gemini'.")


def _gemini(system: str, prompt: str, schema: dict[str, Any]) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise LLMError("The assistant isn't set up yet: add GEMINI_API_KEY to .env.")
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    try:
        client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS)
        )
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.2,
            ),
        )
    except errors.ClientError as error:
        if getattr(error, "code", None) == 429:
            raise LLMError(
                "The assistant is busy (rate limit reached). Try again in a minute."
            ) from error
        raise LLMError(
            "The assistant couldn't answer. Check GEMINI_API_KEY and GEMINI_MODEL."
        ) from error
    except Exception as error:  # SDK and network libraries raise many types
        raise LLMError(
            "The assistant couldn't be reached. Please try again."
        ) from error
    text = response.text
    if not text:
        raise LLMError("The assistant gave an empty answer. Please try rephrasing.")
    return text
