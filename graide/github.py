"""Minimal GitHub/git repository toolkit.

Clone a public repository, inspect bounded history, and list safe tracked files.

    repo = clone("https://github.com/example/repo")
    files = list_files(repo)
    prompt = format_history_for_llm(repo)
"""

from __future__ import annotations

import random
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

CommandRunner = Callable[..., str]


@dataclass(frozen=True)
class GitUser:
    email: str
    name: str


@dataclass(frozen=True)
class GitFile:
    name: str
    repository: GitRepository = field(repr=False)
    path: Path

    def get_text(self) -> str:
        return self.path.read_text(encoding="utf-8")


@dataclass
class GitCommit:
    hash: str
    message: str
    author: GitUser
    changes: dict[GitFile, str] = field(default_factory=dict)


@dataclass(eq=False)
class GitRepository:
    name: str
    url: str
    path: Path
    contributors: list[GitUser] = field(default_factory=list)
    history: list[GitCommit] = field(default_factory=list)
    temp_root: Path | None = None

    def cleanup(self):
        if self.temp_root is not None:
            shutil.rmtree(self.temp_root, ignore_errors=True)


def clone(clone_url: str, *, runner: CommandRunner | None = None, timeout: float | None = 60,
          clone_args: tuple[str, ...] = (), max_commits: int = 50, executable: str = "git",
          temp_root: Path | None = None) -> GitRepository:
    name = _repo_name_from_url(clone_url)
    temp_root = Path(tempfile.mkdtemp(prefix="gitrepo_", dir=temp_root))
    target = temp_root / name
    try:
        _call([executable, "clone", *clone_args, "--", clone_url, str(target)], runner, timeout)
        repo = GitRepository(name=name, url=clone_url, path=target, temp_root=temp_root)
        repo.history = _load_history(repo, runner=runner, timeout=timeout, max_commits=max_commits,
                                     executable=executable)
        return repo
    except Exception:
        shutil.rmtree(temp_root, ignore_errors=True)
        raise


def list_files(repository: GitRepository, *, runner: CommandRunner | None = None,
               timeout: float | None = None, executable: str = "git") -> list[GitFile]:
    raw = _git(repository.path, "ls-files", "-z", runner=runner, timeout=timeout, executable=executable)
    root = repository.path.resolve()
    files = []
    for rel in raw.split("\x00"):
        if not rel:
            continue
        candidate = repository.path / rel
        try:
            resolved = candidate.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError):
            continue
        if candidate.is_symlink() or not resolved.is_file():
            continue
        files.append(GitFile(name=Path(rel).name, repository=repository, path=candidate))
    return files


def get_random_file(repository: GitRepository, *, runner: CommandRunner | None = None,
                    timeout: float | None = None, executable: str = "git") -> GitFile:
    files = list_files(repository, runner=runner, timeout=timeout, executable=executable)
    if not files:
        raise ValueError(f"Repository {repository.name!r} has no safe files")
    return random.choice(files)


def current_commit(repository: GitRepository, *, runner: CommandRunner | None = None,
                   timeout: float | None = None, executable: str = "git") -> str:
    return _git(repository.path, "rev-parse", "HEAD", runner=runner, timeout=timeout,
                executable=executable).strip()


def format_history_for_llm(repository: GitRepository, max_chars: int | None = None) -> str:
    lines = [
        f"Repository: {repository.name}",
        f"URL: {repository.url}",
        f"Contributors: {', '.join(user.name for user in repository.contributors)}",
        f"Total commits: {len(repository.history)}",
        "",
        "Commit history (newest first):",
        "",
    ]
    for commit in repository.history:
        lines.append(f"commit {commit.hash[:10]}")
        lines.append(f"Author: {commit.author.name}")
        lines.append("Message:")
        for message_line in commit.message.splitlines() or [""]:
            lines.append(f"    {message_line[:500]}")
        if commit.changes:
            lines.append("Changes:")
            for file, change in commit.changes.items():
                rel = file.path.relative_to(repository.path)
                lines.append(f"    {change}: {rel}")
        lines.append("")
    text = "\n".join(lines)
    if max_chars and len(text) > max_chars:
        head = max_chars * 2 // 3
        tail = max_chars - head
        omitted = len(text) - head - tail
        return f"{text[:head]}\n\n... [{omitted} characters omitted] ...\n\n{text[-tail:]}"
    return text


_STATUS_MAP = {
    "A": "added",
    "M": "modified",
    "D": "deleted",
    "R": "renamed",
    "C": "copied",
    "T": "type changed",
}


def _call(args: list[str], runner: CommandRunner | None, timeout: float | None) -> str:
    if runner is not None:
        return runner(args, timeout=timeout)
    return _run_command(args, timeout=timeout)


def _run_command(args: list[str], *, timeout: float | None = None) -> str:
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
    )
    return result.stdout


def _git(repo_path: Path, *args: str, runner: CommandRunner | None = None,
         timeout: float | None = None, executable: str = "git") -> str:
    return _call([executable, "-C", str(repo_path), *args], runner, timeout)


def _repo_name_from_url(url: str) -> str:
    name = url.rstrip("/").split("/")[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return name or "repository"


def _load_history(repository: GitRepository, *, runner: CommandRunner | None = None,
                  timeout: float | None = None, max_commits: int = 50,
                  executable: str = "git") -> list[GitCommit]:
    commit_sep = "\x1e"
    field_sep = "\x1f"
    fmt = commit_sep + field_sep.join(["%H", "%an", "%ae", "%B"]) + field_sep
    out = _git(repository.path, "log", "--name-status", "-M", "--no-color",
               f"--max-count={max_commits}", f"--pretty=format:{fmt}",
               runner=runner, timeout=timeout, executable=executable)

    users: dict[str, GitUser] = {}
    files: dict[Path, GitFile] = {}

    def get_file(rel_path: str) -> GitFile:
        path = repository.path / rel_path
        if path not in files:
            files[path] = GitFile(name=Path(rel_path).name, repository=repository, path=path)
        return files[path]

    commits: list[GitCommit] = []
    for chunk in out.split(commit_sep):
        if not chunk.strip():
            continue
        parts = chunk.split(field_sep, 4)
        if len(parts) != 5:
            continue
        commit_hash, author_name, author_email, message, rest = parts
        author = users.setdefault(author_email, GitUser(email=author_email, name=author_name))
        commit = GitCommit(hash=commit_hash.strip(), message=message.strip(), author=author)
        for line in rest.strip().splitlines():
            columns = line.split("\t")
            if len(columns) < 2:
                continue
            status = columns[0][0]
            commit.changes[get_file(columns[-1])] = _STATUS_MAP.get(status, status)
        commits.append(commit)

    repository.contributors = list(users.values())
    return commits
