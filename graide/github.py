"""Minimal GitHub/git repository toolkit.

Clone a repository, inspect its commit history, pick a random file, and
format the history as text for an LLM. Requires the `git` CLI on PATH.

    repo = clone("https://github.com/octocat/Hello-World.git")
    file = get_random_file(repo)
    prompt = format_history_for_llm(repo)
"""

from __future__ import annotations

import random
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GitUser:
    """A person who authored commits, identified by name and email."""
    email: str
    name: str


@dataclass(frozen=True)
class GitFile:
    """A file inside a cloned repository.

    Frozen so it is hashable and can be used as a key in `GitCommit.changes`.
    """
    name: str
    repository: GitRepository = field(repr=False)
    path: Path

    def get_text(self) -> str:
        """Return the file's current contents from disk."""
        return self.path.read_text()


@dataclass
class GitCommit:
    """A single commit and the files it touched."""
    hash: str
    message: str
    author: GitUser
    # file -> change type: "added", "modified", "deleted", "renamed", ...
    changes: dict[GitFile, str] = field(default_factory=dict)


@dataclass(eq=False)  # identity-based eq/hash avoids recursive comparison
class GitRepository:
    """A locally cloned repository with its parsed history."""
    name: str
    url: str  # link to the repository
    path: Path  # local checkout directory
    contributors: list[GitUser] = field(default_factory=list)
    history: list[GitCommit] = field(default_factory=list)  # newest first


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def clone(cloneUrl: str) -> GitRepository:
    """Clone `cloneUrl` into a temp directory and load its full history.

    Raises `subprocess.CalledProcessError` if the clone fails.
    """
    name = _repo_name_from_url(cloneUrl)
    target = Path(tempfile.mkdtemp(prefix="gitrepo_")) / name
    subprocess.run(
        ["git", "clone", cloneUrl, str(target)],
        capture_output=True,
        text=True,
        check=True,
    )

    repo = GitRepository(name=name, url=cloneUrl, path=target)
    repo.history = _load_history(repo)
    return repo


def get_random_file(repository: GitRepository) -> GitFile:
    """Return a random tracked file from the repository's current checkout.

    Raises `ValueError` if the repository contains no files.
    """
    tracked = _git(repository.path, "ls-files", "-z").split("\x00")
    tracked = [t for t in tracked if t and (repository.path / t).is_file()]
    if not tracked:
        raise ValueError(f"Repository {repository.name!r} has no files")

    rel = random.choice(tracked)
    return GitFile(name=Path(rel).name, repository=repository, path=repository.path / rel)


def format_history_for_llm(repository: GitRepository) -> str:
    """Render repository metadata and commit history as plain text.

    Note: the full history is included, which can be very large. Consider
    truncating before sending to a model.
    """
    lines = [
        f"Repository: {repository.name}",
        f"URL: {repository.url}",
        f"Contributors: {', '.join(f'{u.name} <{u.email}>' for u in repository.contributors)}",
        f"Total commits: {len(repository.history)}",
        "",
        "Commit history (newest first):",
        "",
    ]

    for commit in repository.history:
        lines.append(f"commit {commit.hash[:10]}")
        lines.append(f"Author: {commit.author.name} <{commit.author.email}>")
        lines.append("Message:")
        for msg_line in commit.message.splitlines() or [""]:
            lines.append(f"    {msg_line}")
        if commit.changes:
            lines.append("Changes:")
            for file, change in commit.changes.items():
                rel = file.path.relative_to(repository.path)
                lines.append(f"    {change}: {rel}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

# Maps `git log --name-status` letters to readable change types.
_STATUS_MAP = {
    "A": "added",
    "M": "modified",
    "D": "deleted",
    "R": "renamed",
    "C": "copied",
    "T": "type changed",
}


def _git(repo_path: Path, *args: str) -> str:
    """Run a git command inside `repo_path` and return its stdout."""
    result = subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def _repo_name_from_url(url: str) -> str:
    """Extract the repository name from a clone URL (strips `.git`)."""
    name = url.rstrip("/").split("/")[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return name


def _load_history(repo: GitRepository) -> list[GitCommit]:
    """Parse `git log` into GitCommit objects and populate `repo.contributors`.

    Uses ASCII record/unit separators so multi-line commit messages can't
    break parsing. Returns an empty list for repositories with no commits.
    """
    commit_sep = "\x1e"
    field_sep = "\x1f"
    fmt = commit_sep + field_sep.join(["%H", "%an", "%ae", "%B"]) + field_sep

    try:
        out = _git(
            repo.path, "log", "--name-status", "-M", "--no-color",
            f"--pretty=format:{fmt}",
        )
    except subprocess.CalledProcessError:
        return []  # e.g. empty repository

    users: dict[str, GitUser] = {}   # deduplicate authors by email
    files: dict[Path, GitFile] = {}  # deduplicate GitFile objects by path

    def get_file(rel_path: str) -> GitFile:
        p = repo.path / rel_path
        if p not in files:
            files[p] = GitFile(name=Path(rel_path).name, repository=repo, path=p)
        return files[p]

    commits: list[GitCommit] = []
    for chunk in out.split(commit_sep):
        if not chunk.strip():
            continue
        commit_hash, an, ae, message, rest = chunk.split(field_sep, 4)

        author = users.setdefault(ae, GitUser(email=ae, name=an))
        commit = GitCommit(hash=commit_hash.strip(), message=message.strip(), author=author)

        for line in rest.strip().splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            status = parts[0][0]
            # For renames/copies the new path is the last column.
            commit.changes[get_file(parts[-1])] = _STATUS_MAP.get(status, status)

        commits.append(commit)

    repo.contributors = list(users.values())
    return commits
