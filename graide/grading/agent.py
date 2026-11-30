from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from crewai import Agent, Crew, LLM, Process, Task
from crewai.tools import BaseTool
from django.conf import settings
from pydantic import BaseModel, Field

from . import llm

SKIP_DIRS = {'.git', '__pycache__', '.venv', 'node_modules', '.mypy_cache', '.pytest_cache'}
MAX_GIT_LOG_COMMITS = 20
MAX_GREP_MATCHES = 60
MAX_GREP_LINE_CHARS = 300


class RepositoryGrade(BaseModel):
    score: float = Field(ge=0, le=10)
    justification: str = Field(min_length=1)


class _PathInput(BaseModel):
    rel_path: str = Field(default='.', description='Path relative to the repository root; use "." for the root.')


class _ReadFileInput(BaseModel):
    rel_path: str = Field(..., description='Path of a text file relative to the repository root.')


class _GrepInput(BaseModel):
    pattern: str = Field(..., description='Python regular expression to search for.')
    rel_path: str = Field(default='.', description='Directory to search, relative to the repository root.')


class _GitLogInput(BaseModel):
    limit: int = Field(default=MAX_GIT_LOG_COMMITS, ge=1, le=MAX_GIT_LOG_COMMITS)


class _RepoTool(BaseTool):
    root: Path = Field(exclude=True)


class ListDirectoryTool(_RepoTool):
    name: str = 'list_directory'
    description: str = 'List files and folders inside the repository. Directories end with /. Use "." for the root.'
    args_schema: type[BaseModel] = _PathInput

    def _run(self, rel_path: str = '.') -> str:
        try:
            path = _safe_path(self.root, rel_path)
            if not path.is_dir():
                return f"Error: '{rel_path}' is not a directory"
            entries = sorted(path.iterdir(), key=lambda entry: (entry.is_file(), entry.name))
            visible = []
            for entry in entries:
                if entry.name in SKIP_DIRS or entry.is_symlink():
                    continue
                try:
                    entry.resolve().relative_to(self.root)
                except ValueError:
                    continue
                visible.append(entry.name + ('/' if entry.is_dir() else ''))
            return '\n'.join(visible) or '(empty)'
        except (OSError, ValueError) as exc:
            return f'Error: {exc}'


class ReadFileTool(_RepoTool):
    name: str = 'read_file'
    description: str = 'Read a UTF-8 text file inside the repository. Large files are truncated.'
    args_schema: type[BaseModel] = _ReadFileInput

    def _run(self, rel_path: str) -> str:
        try:
            path = _safe_path(self.root, rel_path)
            if path.is_symlink() or not path.is_file():
                return f"Error: '{rel_path}' is not a file"
            limit = max(1, settings.GRAIDE_MAX_CODE_CHARS)
            with path.open('rb') as handle:
                raw = handle.read(limit + 1)
            if b'\x00' in raw:
                return f"Error: '{rel_path}' looks like a binary file"
            text = raw[:limit].decode('utf-8', errors='replace')
            if len(raw) > limit:
                text += '\n...[truncated]'
            return text
        except (OSError, ValueError) as exc:
            return f'Error: {exc}'


class GrepTool(_RepoTool):
    name: str = 'grep'
    description: str = 'Search repository text files with a Python regular expression and return matching lines.'
    args_schema: type[BaseModel] = _GrepInput

    def _run(self, pattern: str, rel_path: str = '.') -> str:
        try:
            regex = re.compile(pattern)
            root = _safe_path(self.root, rel_path)
            if not root.is_dir():
                return f"Error: '{rel_path}' is not a directory"
        except (re.error, OSError, ValueError) as exc:
            return f'Error: {exc}'

        matches = []
        used = 0
        limit = max(1, settings.GRAIDE_MAX_CONTEXT_CHARS)
        file_limit = max(1, settings.GRAIDE_MAX_CODE_CHARS) * 4
        for directory, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs
                       if name not in SKIP_DIRS and not (Path(directory) / name).is_symlink()]
            for filename in sorted(files):
                path = Path(directory) / filename
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    path.resolve().relative_to(self.root)
                    if path.stat().st_size > file_limit:
                        continue
                    text = path.read_text(encoding='utf-8', errors='replace')
                except (OSError, ValueError):
                    continue
                if '\x00' in text:
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if not regex.search(line):
                        continue
                    rel = path.relative_to(self.root).as_posix()
                    rendered = f'{rel}:{number}: {_clip(line, MAX_GREP_LINE_CHARS)}'
                    matches.append(rendered)
                    used += len(rendered) + 1
                    if len(matches) >= MAX_GREP_MATCHES or used >= limit:
                        return _clip('\n'.join(matches), limit)
        return '\n'.join(matches) or 'No matches'


class GitLogTool(_RepoTool):
    name: str = 'git_log'
    description: str = 'Show recent git commits in the repository, one line per commit.'
    args_schema: type[BaseModel] = _GitLogInput

    def _run(self, limit: int = MAX_GIT_LOG_COMMITS) -> str:
        args = [settings.GIT_EXECUTABLE, '-C', str(self.root), 'log', '--oneline', '-n', str(limit)]
        try:
            completed = subprocess.run(args, capture_output=True, text=True,
                                       timeout=settings.GIT_COMMAND_TIMEOUT, check=True)
        except subprocess.TimeoutExpired:
            return 'Error: git log timed out'
        except subprocess.CalledProcessError as exc:
            return f"Error: git log failed: {(exc.stderr or '').strip() or exc}"
        except OSError as exc:
            return f'Error: {exc}'
        return _clip(completed.stdout.strip() or '(no commits)', settings.GRAIDE_MAX_CONTEXT_CHARS)


def make_tools(repo_path: Path) -> list[BaseTool]:
    root = Path(repo_path).resolve()
    return [ListDirectoryTool(root=root), ReadFileTool(root=root), GrepTool(root=root), GitLogTool(root=root)]


def backend(aspect, llm_prompt, repo_path, model=None):
    try:
        reviewer = Agent(
            role='Repository Code Reviewer',
            goal=f'Assess one code quality aspect of a repository from concrete file evidence: {aspect}',
            backstory='You are a senior research-software reviewer. You inspect files before judging and cite evidence.',
            tools=make_tools(repo_path),
            llm=_build_llm(model),
            max_iter=settings.GRAIDE_AGENT_MAX_ITER,
            allow_delegation=False,
            verbose=False,
        )
        instructions = (llm_prompt or '').strip() or 'Use your own judgement for this aspect.'
        task = Task(
            description=(
                f'Code quality aspect: {aspect}\n\n'
                f'Grading instructions:\n{instructions}\n\n'
                'Start by listing the repository root, then read the files relevant to this aspect. '
                'Use grep and git_log when they help. Do not guess about files you have not inspected. '
                'Cite file names in the justification. Answer only with the requested JSON object.'
            ),
            expected_output='A JSON object with score (number 0-10) and justification (2-4 sentences citing files).',
            agent=reviewer,
            output_pydantic=RepositoryGrade,
        )
        crew = Crew(agents=[reviewer], tasks=[task], process=Process.sequential, verbose=False)
        result = crew.kickoff()
    except SystemExit as exc:
        raise llm.LLMError('The repository agent stopped because its context window was exceeded; '
                           'raise OLLAMA_NUM_CTX or use a smaller repository.') from exc
    except Exception as exc:
        raise llm.LLMError(f'Repository agent failed: {exc}') from exc
    return _grade_result(result)


def _safe_path(root: Path, rel_path: str) -> Path:
    base = Path(root).resolve()
    candidate = (base / str(rel_path or '.')).resolve()
    if not candidate.is_relative_to(base):
        raise ValueError('Path escapes repository root')
    if any(part in SKIP_DIRS for part in candidate.relative_to(base).parts):
        raise ValueError('Git internals and dependency folders are not available')
    return candidate


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    tail = limit - head
    return f'{text[:head]}\n... [{len(text) - limit} characters omitted] ...\n{text[-tail:]}'


def _build_llm(model=None):
    base_url = settings.OLLAMA_URL.rstrip('/')
    if not base_url.endswith('/v1'):
        base_url += '/v1'
    name = str(model or settings.OLLAMA_MODEL).removeprefix('ollama/')
    return LLM(model=name, custom_openai=True, base_url=base_url, api_key='ollama',
               timeout=settings.OLLAMA_TIMEOUT, temperature=0,
               context_window_size=settings.OLLAMA_NUM_CTX, max_tokens=1024)


def _grade_result(result: Any):
    grade = getattr(result, 'pydantic', None)
    raw = _raw_output(result)
    if grade is None:
        score, justification = llm.parse_grade(raw)
        return {'score': score, 'justification': justification, 'raw': raw}
    payload = _grade_payload(grade)
    score, justification = llm.parse_grade(json.dumps(payload))
    return {'score': score, 'justification': justification, 'raw': raw or json.dumps(payload)}


def _raw_output(result: Any) -> str:
    if isinstance(result, dict):
        return json.dumps(result)
    raw = getattr(result, 'raw', '')
    return str(raw) if raw else str(result)


def _grade_payload(grade: Any) -> dict:
    if isinstance(grade, dict):
        return grade
    if hasattr(grade, 'model_dump'):
        return grade.model_dump()
    return {'score': getattr(grade, 'score', None), 'justification': getattr(grade, 'justification', '')}
