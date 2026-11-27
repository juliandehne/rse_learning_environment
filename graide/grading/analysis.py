"""The four analysis paths for a criterion.

=============  =====================================================  ==========================
level          material                                               who analyses it
=============  =====================================================  ==========================
git_history    commit history of the assignment repository            Ollama (one prompt)
file_tree      list of tracked files of the assignment repository     Ollama (one prompt)
single_file    the uploaded submission file                           Ollama (one prompt)
repository     the whole cloned repository                            agent backend, if enabled
=============  =====================================================  ==========================

What is available is configured in ``config/capabilities.toml``
(``settings.GRAIDE_CAPABILITIES``). The repository is cloned with the
``github.py`` toolkit at most once per grading run, and only if a criterion
needs it.
"""

import os
import shutil
import stat
from importlib import import_module

from django.conf import settings

from .models import AnalysisLevel

LEVEL_LABELS = dict(AnalysisLevel.choices)

def capabilities():
    return settings.GRAIDE_CAPABILITIES


def support(level):
    """Return (supported, reason_if_not) for an analysis level under the current capabilities."""
    caps = capabilities()
    if level == AnalysisLevel.REPOSITORY:
        if not caps.get("agent_available"):
            return False, ("Needs an agent-like system that can analyse a whole repository; "
                           "none is configured (agent_available = false in config/capabilities.toml).")
        if not caps.get("agent_backend"):
            return False, "agent_available is true, but no agent_backend is set in config/capabilities.toml."
        return True, ""
    if level not in caps.get("ollama_levels", []):
        return False, (f"The analysis level “{LEVEL_LABELS.get(level, level)}” is not enabled "
                       "(ollama_levels in config/capabilities.toml).")
    return True, ""


def needs_repository(levels):
    return any(lv in (AnalysisLevel.GIT_HISTORY, AnalysisLevel.FILE_TREE, AnalysisLevel.REPOSITORY)
               and support(lv)[0] for lv in levels)


def truncate(text, limit=None):
    """Shorten long text to about `limit` chars, keeping head and tail. Returns (text, was_truncated)."""
    limit = limit or settings.GRAIDE_MAX_CONTEXT_CHARS
    if len(text) <= limit:
        return text, False
    head = limit * 2 // 3
    tail = limit - head
    omitted = len(text) - head - tail
    return f"{text[:head]}\n\n... [{omitted} characters omitted] ...\n\n{text[-tail:]}", True


def _gitkit():
    # graide/github.py (repository toolkit); BASE_DIR is on sys.path when Django runs.
    return import_module("github")


class RepositoryContext:
    """Clones the assignment repository on first use and renders the repository-level materials."""

    def __init__(self, url):
        self.url = url
        self._repo = None
        self._error = None

    @property
    def repo(self):
        if self._error:
            raise RepositoryError(self._error)
        if self._repo is None:
            if not self.url:
                self._error = "The assignment has no repository link."
                raise RepositoryError(self._error)
            try:
                gitkit = _gitkit()
                self._repo = gitkit.clone(
                    self.url,
                    timeout=settings.GIT_CLONE_TIMEOUT,
                    clone_args=("--depth", str(settings.GRAIDE_REPO_MAX_COMMITS), "--single-branch",
                                "--no-tags", "--no-recurse-submodules"),
                    max_commits=settings.GRAIDE_REPO_MAX_COMMITS,
                    executable=settings.GIT_EXECUTABLE,
                    temp_root=settings.GRAIDE_REPO_TEMP_ROOT,
                )
            except Exception as exc:  # noqa: BLE001 - git missing, private repo, bad URL, ...
                stderr = getattr(exc, "stderr", "") or ""
                self._error = f"Could not clone {self.url}: {stderr.strip() or exc}"
                raise RepositoryError(self._error) from exc
        return self._repo

    def file_tree(self):
        repo = self.repo
        files = _gitkit().list_files(repo, timeout=settings.GIT_COMMAND_TIMEOUT,
                                     executable=settings.GIT_EXECUTABLE)
        names = [f.path.relative_to(repo.path).as_posix() for f in files]
        return f"{len(names)} tracked files\n\n" + "\n".join(names)

    def git_history(self):
        return _gitkit().format_history_for_llm(self.repo)

    def material(self, level):
        if level == AnalysisLevel.FILE_TREE:
            return self.file_tree()
        if level == AnalysisLevel.GIT_HISTORY:
            return self.git_history()
        raise ValueError(level)

    def cleanup(self):
        if self._repo is not None:
            cleaner = getattr(self._repo, "cleanup", None)
            if callable(cleaner):
                cleaner()
            else:
                shutil.rmtree(self._repo.path.parent, onexc=_make_writable_and_retry)
            self._repo = None


class RepositoryError(Exception):
    pass


def _make_writable_and_retry(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def agent_backend():
    """Import the configured whole-repository backend callable."""
    dotted = capabilities().get("agent_backend", "")
    module, _, name = dotted.rpartition(".")
    return getattr(import_module(module), name)
