# Conversation: Designing a Code Grading Agent with CrewAI

## User

I am designing a code grading system. I want to design an agentic solution where a LLM gets the tools to explore the file tree (under a root-path of the given repository) and read files of a locally cloned git repo. use crewai, keep code small and simple and easy to understand and extend

## Claude

# Code Grading Agent with CrewAI

Here's a minimal, extensible design: two file-system tools (sandboxed to the repo root), one agent, one task.

## Install

```bash
pip install crewai crewai-tools
```

## `grader.py`

```python
from pathlib import Path

from crewai import Agent, Crew, Task
from crewai.tools import tool

REPO_ROOT = Path("path/to/cloned/repo").resolve()
MAX_FILE_CHARS = 20_000  # keep the LLM context under control


def _safe_path(rel_path: str) -> Path:
    """Resolve a path and make sure it stays inside REPO_ROOT."""
    p = (REPO_ROOT / rel_path).resolve()
    if not p.is_relative_to(REPO_ROOT):
        raise ValueError("Path escapes repository root")
    return p


@tool("list_directory")
def list_directory(rel_path: str = ".") -> str:
    """List files and folders in a directory, relative to the repo root.
    Directories end with '/'. Use '.' for the root."""
    try:
        p = _safe_path(rel_path)
        if not p.is_dir():
            return f"Error: '{rel_path}' is not a directory"
        entries = sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name))
        return "\n".join(
            e.name + ("/" if e.is_dir() else "")
            for e in entries
            if e.name != ".git"
        ) or "(empty)"
    except Exception as e:
        return f"Error: {e}"


@tool("read_file")
def read_file(rel_path: str) -> str:
    """Read a text file, relative to the repo root. Large files are truncated."""
    try:
        p = _safe_path(rel_path)
        if not p.is_file():
            return f"Error: '{rel_path}' is not a file"
        text = p.read_text(encoding="utf-8", errors="replace")
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + "\n...[truncated]"
        return text
    except Exception as e:
        return f"Error: {e}"


grader = Agent(
    role="Code Reviewer",
    goal="Explore a repository and grade its code quality fairly and concretely.",
    backstory=(
        "You are a senior engineer who reviews student and professional code. "
        "You always inspect the actual files before judging, and you cite "
        "file names as evidence."
    ),
    tools=[list_directory, read_file],
    llm="gpt-4o",  # any LiteLLM model string works
    verbose=True,
)

grading_task = Task(
    description=(
        "Grade the repository using this rubric (0-10 each):\n"
        "{rubric}\n\n"
        "Start by listing the root directory, then read the files you need. "
        "Do not guess about files you have not read."
    ),
    expected_output=(
        "A markdown report with a score and 1-2 sentence justification per "
        "criterion (citing files), followed by a total score and a short summary."
    ),
    agent=grader,
)

if __name__ == "__main__":
    rubric = (
        "- Readability: naming, structure, comments\n"
        "- Correctness: does the logic look right, edge cases handled\n"
        "- Testing: presence and quality of tests\n"
        "- Documentation: README, docstrings"
    )
    crew = Crew(agents=[grader], tasks=[grading_task])
    result = crew.kickoff(inputs={"rubric": rubric})
    print(result.raw)
```

## Design notes

- **Sandboxing:** `_safe_path` blocks `../` traversal and symlink escapes (via `resolve()` + `is_relative_to`). The agent can only see inside the repo.
- **Tool errors return strings** instead of raising, so the LLM can read the error and recover (e.g. retry with a corrected path).
- **Truncation** protects the context window; the agent can still see that a file was cut off.
- **`.git` is hidden** from listings to avoid wasting tokens on internals.
- **Rubric is an input**, so you can change grading criteria without touching code.

## Easy extensions

| Goal | Change |
|---|---|
| Structured output | Add `output_pydantic=GradeReport` to the `Task` (e.g. a model with `scores: dict[str, int]`, `total: int`, `summary: str`) |
| Search code | Add a `grep(pattern)` tool using `subprocess.run(["grep", "-rn", pattern, str(REPO_ROOT)])` or Python `re` |
| Run tests | Add a `run_tests` tool (do this inside a container/sandbox, never on the host) |
| Git history | Add a `git_log` tool calling `git -C REPO_ROOT log --oneline -n 20` |
| Multiple reviewers | Add more `Agent`s (e.g. security, testing) with their own tasks and let the Crew aggregate them |
| Per-repo runs | Make `REPO_ROOT` a parameter via a tool factory: `def make_tools(root: Path): ...` |

## Tips for grading quality

1. **Give the rubric concrete anchors** (e.g. "0-3: no tests, 4-7: some unit tests, 8-10: good coverage with edge cases") to reduce score variance.
2. **Cap agent iterations** with `max_iter=15` on the `Agent` to bound cost on large repos.
3. **Run it more than once** (or use a second reviewer agent) and compare scores if you need consistency.

If you tell me what you're grading (student assignments vs. production repos, one language vs. many), I can tailor the rubric, add a structured output model, or extend the toolset.

## User

output this whole conversation in the markdown format for me to copy to github
