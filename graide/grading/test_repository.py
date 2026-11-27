import shutil
import subprocess
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from . import repository

LOG = (
    "\x1e" + "a" * 40 + "\x1fAlice\x1falice@example.com\x1fInitial commit"
    "\x1fM\tmain.py\x1f"
)


def make_runner():
    calls = []

    def runner(args, *, timeout=None):
        calls.append(args)
        if args[1] == "clone":
            target = Path(args[-1])
            target.mkdir(parents=True)
            (target / "README.md").write_text("readme text", encoding="utf-8")
            (target / "main.py").write_text("print(1)", encoding="utf-8")
            (target / ".env").write_text("SECRET=1", encoding="utf-8")
            (target / "notes.bin").write_bytes(b"\x00\x01\x02")
            (target / "link.py").symlink_to(target / "main.py")
            return ""
        if args[-2:] == ["rev-parse", "HEAD"]:
            return "a" * 40 + "\n"
        if "ls-files" in args:
            return "README.md\0main.py\0.env\0notes.bin\0link.py\0"
        if "log" in args:
            return LOG
        return ""

    return runner, calls


@override_settings(GITHUB_HOSTS=["github.com"], GIT_EXECUTABLE="git", GIT_CLONE_TIMEOUT=5,
                   GIT_COMMAND_TIMEOUT=5, GRAIDE_REPO_MAX_COMMITS=5, GRAIDE_REPO_MAX_FILES=5,
                   GRAIDE_REPO_FILE_CHARS=100, GRAIDE_REPO_EVIDENCE_CHARS=2000)
class RepositoryServiceTests(SimpleTestCase):
    def setUp(self):
        self.temp_root = tempfile.mkdtemp(prefix="graide-repo-test-")

    def tearDown(self):
        shutil.rmtree(self.temp_root, ignore_errors=True)

    def test_validate_github_url(self):
        self.assertEqual(repository.validate_github_url("https://github.com/Owner/Repo.GIT"),
                         "https://github.com/Owner/Repo")
        self.assertEqual(repository.validate_github_url("https://github.com:443/owner/repo/"),
                         "https://github.com/owner/repo")
        for bad in (
            "http://github.com/owner/repo",
            "https://example.com/owner/repo",
            "https://user:pass@github.com/owner/repo",
            "https://github.com/owner/repo?x=1",
            "https://github.com/owner/repo#readme",
            "https://github.com/owner/repo/extra",
            "git@github.com:owner/repo.git",
            "/tmp/repo",
        ):
            with self.subTest(bad=bad), self.assertRaises(repository.RepositoryError):
                repository.validate_github_url(bad)

    def test_build_evidence_filters_unsafe_files_and_cleans_up(self):
        runner, calls = make_runner()
        with override_settings(GRAIDE_REPO_TEMP_ROOT=self.temp_root):
            evidence = repository.build_evidence("https://github.com/example/repo", runner=runner)
        self.assertEqual(evidence.commit, "a" * 40)
        self.assertEqual(evidence.files, ("README.md", "main.py"))
        self.assertIn("Commit: " + "a" * 40, evidence.text)
        self.assertIn("Initial commit", evidence.text)
        self.assertIn("--- README.md ---", evidence.text)
        self.assertIn("print(1)", evidence.text)
        self.assertNotIn("SECRET=1", evidence.text)
        self.assertNotIn("notes.bin", evidence.text)
        self.assertNotIn("link.py", evidence.text)
        self.assertNotIn("alice@example.com", evidence.text)
        self.assertFalse(evidence.truncated)
        self.assertTrue(any("--depth" in call for call in calls))
        self.assertTrue(any("--" in call for call in calls))
        self.assertEqual(list(Path(self.temp_root).iterdir()), [])

    def test_git_failure_becomes_repository_error(self):
        def failing(args, *, timeout=None):
            raise subprocess.CalledProcessError(1, args, stderr="fatal: repository not found")

        with override_settings(GRAIDE_REPO_TEMP_ROOT=self.temp_root), \
                self.assertRaisesMessage(repository.RepositoryError, "repository not found"):
            repository.build_evidence("https://github.com/example/missing", runner=failing)
        self.assertEqual(list(Path(self.temp_root).iterdir()), [])
