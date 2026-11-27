"""Minimal client for a local Ollama server (stdlib only).

Everything that talks to the LLM goes through :func:`grade_criterion`, so tests
can patch ``grading.llm.grade_criterion`` (or ``grading.llm.chat``).
"""

import json
import re
import socket
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings

SYSTEM_PROMPT = (
    "You are a strict but fair reviewer of research software. You assess exactly one "
    "code quality aspect of the submitted material (a code file, a repository file listing "
    "or a git commit history) and nothing else. Answer only with a JSON "
    'object of the form {"score": <number 0-10>, "justification": "<2-4 sentences>"}. '
    "0 means the aspect is absent or very poor, 10 means excellent. If the grading "
    "instructions ask for PASS/FAIL, answer 10 for PASS and 0 for FAIL."
)

# JSON schema passed as Ollama's `format` (structured outputs).
RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "number", "minimum": 0, "maximum": 10},
        "justification": {"type": "string"},
    },
    "required": ["score", "justification"],
}


class LLMError(Exception):
    """A grading call failed; the message is shown to the user."""

    def __init__(self, message, raw=""):
        super().__init__(message)
        self.raw = raw


def truncate_code(code, limit=None):
    """Shorten long code to about `limit` chars, keeping the head and the tail.

    Returns (code, was_truncated).
    """
    limit = limit or settings.GRAIDE_MAX_CODE_CHARS
    if len(code) <= limit:
        return code, False
    head = limit * 2 // 3
    tail = limit - head
    omitted = len(code) - head - tail
    return f"{code[:head]}\n\n... [{omitted} characters omitted] ...\n\n{code[-tail:]}", True


MATERIAL_INTRO = {
    "single_file": "Submitted file: {label}",
    "file_tree": "File listing of the repository {label} (all tracked files, one per line)",
    "git_history": "Git commit history of the repository {label}",
}


def build_messages(aspect, llm_prompt, code, filename="", level="single_file"):
    instructions = llm_prompt.strip() or "(no specific instructions: use your own judgement for this aspect)"
    intro = MATERIAL_INTRO.get(level, MATERIAL_INTRO["single_file"]).format(label=filename or "(unnamed)")
    user = (
        f"Code quality aspect: {aspect}\n\n"
        f"Grading instructions:\n{instructions}\n\n"
        f"{intro}\n"
        f"```\n{code}\n```\n\n"
        'Respond with JSON only: {"score": 0-10, "justification": "..."}'
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def chat(messages, model=None, fmt=None, timeout=None):
    """POST /api/chat (non-streaming) and return the assistant message content."""
    model = model or settings.OLLAMA_MODEL
    url = settings.OLLAMA_URL.rstrip("/") + "/api/chat"
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": fmt or RESPONSE_SCHEMA,
        "options": {"temperature": 0, "num_ctx": settings.OLLAMA_NUM_CTX},
    }
    print(body)
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout or settings.OLLAMA_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = _error_detail(exc)
        if exc.code == 404 or "not found" in detail.lower():
            raise LLMError(f"Ollama model “{model}” is not available ({detail}). "
                           f"Pull it first: ollama pull {model}") from exc
        raise LLMError(f"Ollama returned HTTP {exc.code}: {detail}") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise LLMError(f"Ollama did not answer within {timeout or settings.OLLAMA_TIMEOUT:.0f} s "
                       "(raise OLLAMA_TIMEOUT or use a smaller model).") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise LLMError(f"Ollama did not answer within {timeout or settings.OLLAMA_TIMEOUT:.0f} s.") from exc
        raise LLMError(f"Cannot reach Ollama at {settings.OLLAMA_URL} ({exc.reason}). "
                       f"Is it running? Start it with `ollama serve` and pull the model: "
                       f"ollama pull {model}") from exc
    except (ValueError, OSError) as exc:
        raise LLMError(f"Bad response from Ollama: {exc}") from exc
    try:
        return payload["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise LLMError("Unexpected response from Ollama (no message content).", raw=json.dumps(payload)) from exc


def _error_detail(exc):
    try:
        text = exc.read().decode("utf-8", errors="replace")
        return json.loads(text).get("error", text)
    except Exception:  # noqa: BLE001 - best effort only
        return str(exc.reason)


def parse_grade(content):
    """Parse the model's answer into (score Decimal 0-10, justification)."""
    try:
        data = json.loads(content)
    except ValueError:
        match = re.search(r"\{.*\}", content or "", re.S)  # tolerate code fences / chatter
        try:
            data = json.loads(match.group(0)) if match else None
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise LLMError("The model did not return valid JSON.", raw=content)
    try:
        score = Decimal(str(data["score"]))
    except (KeyError, InvalidOperation, TypeError) as exc:
        raise LLMError("The model's JSON has no numeric “score”.", raw=content) from exc
    if not score.is_finite():
        raise LLMError("The model returned a non-finite score.", raw=content)
    score = min(max(score, Decimal(0)), Decimal(10)).quantize(Decimal("0.1"))
    return score, str(data.get("justification", "")).strip()


def grade_criterion(aspect, llm_prompt, code, filename="", model=None, level="single_file"):
    """Grade one criterion on one text material. Returns dict(score, justification, raw); raises LLMError."""
    raw = chat(build_messages(aspect, llm_prompt, code, filename, level=level), model=model)
    score, justification = parse_grade(raw)
    return {"score": score, "justification": justification, "raw": raw}
