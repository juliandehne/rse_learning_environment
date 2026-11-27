import os
import subprocess
from dataclasses import dataclass
from urllib.parse import urlparse

import github
from django.conf import settings


class RepositoryError(Exception):
    pass


@dataclass(frozen=True)
class RepositoryEvidence:
    text: str
    commit: str
    files: tuple[str, ...]
    truncated: bool


def validate_github_url(url):
    try:
        parsed = urlparse((url or "").strip())
    except ValueError as exc:
        raise RepositoryError("Enter a valid public GitHub HTTPS URL.") from exc
    allowed_hosts = {host.lower() for host in getattr(settings, "GITHUB_HOSTS", ["github.com"])}
    try:
        port = parsed.port
    except ValueError as exc:
        raise RepositoryError("Enter a valid public GitHub HTTPS URL.") from exc
    segments = [segment for segment in parsed.path.split("/") if segment]
    if (parsed.scheme != "https" or parsed.hostname not in allowed_hosts or port not in (None, 443)
            or parsed.username or parsed.password or parsed.query or parsed.fragment or len(segments) != 2):
        raise RepositoryError("Repository evidence requires a public HTTPS URL like https://github.com/owner/repo.")
    owner, repo_name = segments
    if owner in (".", "..") or repo_name in (".", ".."):
        raise RepositoryError("Repository evidence requires a public HTTPS URL like https://github.com/owner/repo.")
    if repo_name.lower().endswith(".git"):
        repo_name = repo_name[:-4]
    if not repo_name:
        raise RepositoryError("Repository evidence requires a public HTTPS URL like https://github.com/owner/repo.")
    return f"https://{parsed.hostname}/{owner}/{repo_name}"


def run_git(args, *, timeout=None):
    env = os.environ.copy()
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ASKPASS": "",
    })
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
        env=env,
    )
    return result.stdout


def build_evidence(url, *, runner=None):
    canonical_url = validate_github_url(url)
    runner = runner or run_git
    max_commits = settings.GRAIDE_REPO_MAX_COMMITS
    clone_args = (
        "--depth", str(max_commits),
        "--single-branch",
        "--no-tags",
        "--no-recurse-submodules",
    )
    repo = None
    try:
        repo = github.clone(canonical_url, runner=runner, timeout=settings.GIT_CLONE_TIMEOUT,
                            clone_args=clone_args, max_commits=max_commits,
                            executable=settings.GIT_EXECUTABLE, temp_root=settings.GRAIDE_REPO_TEMP_ROOT)
        commit = github.current_commit(repo, runner=runner, timeout=settings.GIT_COMMAND_TIMEOUT,
                                       executable=settings.GIT_EXECUTABLE)
        history = github.format_history_for_llm(repo, max_chars=settings.GRAIDE_REPO_EVIDENCE_CHARS // 2)
        tracked = github.list_files(repo, runner=runner, timeout=settings.GIT_COMMAND_TIMEOUT,
                                    executable=settings.GIT_EXECUTABLE)
        file_sections = []
        selected = []
        for tracked_file in sorted(tracked, key=_file_priority):
            if len(selected) >= settings.GRAIDE_REPO_MAX_FILES:
                break
            relative = tracked_file.path.relative_to(repo.path).as_posix()
            if _is_secret(relative):
                continue
            text = _read_text(tracked_file, settings.GRAIDE_REPO_FILE_CHARS)
            if text is None:
                continue
            file_sections.append(f"--- {relative} ---\n{text}")
            selected.append(relative)
        parts = [
            f"Repository: {canonical_url}",
            f"Commit: {commit}",
            "",
            "Commit history:",
            history,
            "",
            f"Files included ({len(selected)}):",
        ]
        parts.extend(f"- {name}" for name in selected)
        parts.append("")
        parts.extend(file_sections)
        text, truncated = _limit("\n".join(parts), settings.GRAIDE_REPO_EVIDENCE_CHARS)
        return RepositoryEvidence(text=text, commit=commit, files=tuple(selected), truncated=truncated)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()
        message = detail[-1] if detail else "git command failed"
        raise RepositoryError(f"Could not read the GitHub repository: {message}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RepositoryError("Timed out reading the GitHub repository. Try a smaller public repository.") from exc
    except OSError as exc:
        raise RepositoryError(f"Could not run git: {exc}") from exc
    finally:
        if repo is not None:
            repo.cleanup()


def _file_priority(tracked_file):
    relative = tracked_file.path.relative_to(tracked_file.repository.path).as_posix().lower()
    name = relative.rsplit("/", 1)[-1]
    if name.startswith("readme"):
        return (0, relative)
    if name in {"pyproject.toml", "setup.cfg", "setup.py", "requirements.txt"}:
        return (1, relative)
    if name.startswith("test") or "/test" in relative:
        return (2, relative)
    if name.endswith((".py", ".js", ".ts", ".c", ".h", ".cpp", ".java", ".go", ".rs", ".r", ".jl")):
        return (3, relative)
    return (4, relative)


def _is_secret(relative):
    lower = relative.lower()
    parts = lower.split("/")
    return any(part in {".env", ".netrc", ".npmrc", ".pypirc", "credentials", "secrets", "id_rsa",
                        "id_ed25519"} or part.endswith((".pem", ".key")) for part in parts)


def _read_text(tracked_file, limit):
    try:
        data = tracked_file.path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if len(text) > limit:
        omitted = len(text) - limit
        return f"{text[:limit]}\n... [{omitted} characters omitted] ..."
    return text


def _limit(text, limit):
    if len(text) <= limit:
        return text, False
    head = limit * 2 // 3
    tail = limit - head
    omitted = len(text) - head - tail
    return f"{text[:head]}\n\n... [{omitted} characters omitted] ...\n\n{text[-tail:]}", True
