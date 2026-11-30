"""Analysis levels (git history / file tree / single file / whole repository) and stopping runs."""

import shutil
import tempfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from . import analysis, builtin, runner
from .models import AnalysisLevel, Assignment, Course, Criterion, GradingRun, GradingTemplate, Submission

User = get_user_model()
MEDIA = tempfile.mkdtemp(prefix="graide-test-media-")
OLLAMA_ONLY = {"agent_available": False, "agent_backend": "",
               "ollama_levels": ["single_file", "file_tree", "git_history"]}
WITH_AGENT = dict(OLLAMA_ONLY, agent_available=True, agent_backend="grading.test_analysis.fake_agent")


def fake_agent(aspect, llm_prompt, repo_path, model):
    return {"score": Decimal("7"), "justification": f"agent looked at {repo_path.name}", "raw": "{}"}


def fake_grade(aspect, llm_prompt, code, filename="", model=None, level="single_file"):
    return {"score": Decimal("5"), "justification": f"{level}|{filename}|{code}", "raw": "{}"}


class FakeGitkit:
    """Stands in for graide/github.py so no network or git is needed."""

    def __init__(self, root):
        self.root, self.clones = root, 0

    def clone(self, url, **kwargs):
        self.clones += 1
        path = Path(self.root) / f"clone{self.clones}" / "b"
        path.mkdir(parents=True)
        return SimpleNamespace(name="a/b", url=url, path=path)

    def list_files(self, repository, **kwargs):
        return [SimpleNamespace(path=repository.path / name) for name in ("README.md", "pyproject.toml")]

    def _git(self, path, *args, **kwargs):
        assert args == ("ls-files",)
        return "README.md\npyproject.toml\n"

    def format_history_for_llm(self, repo):
        return "abc123 first commit"


@override_settings(MEDIA_ROOT=MEDIA, GRAIDE_GRADING_SYNC=True, OLLAMA_MODEL="test-model:1b",
                   GRAIDE_CAPABILITIES=OLLAMA_ONLY)
class AnalysisLevelTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user("t@example.org", "a-Long-pass-123")
        self.template = GradingTemplate.objects.create(owner=self.user, name="Levels")
        for i, level in enumerate(AnalysisLevel.values):
            Criterion.objects.create(template=self.template, aspect=level, llm_prompt="?", weight=1,
                                     position=i, analysis_level=level)
        course = Course.objects.create(owner=self.user, name="C", template=self.template)
        self.assignment = Assignment.objects.create(course=course, name="A", repository_url="https://github.com/a/b")
        self.submission = Submission.objects.create(
            assignment=self.assignment, uploaded_by=self.user, original_filename="main.py", size=4,
            file=SimpleUploadedFile("main.py", b"code"))
        self.tmp = tempfile.mkdtemp(prefix="graide-test-clone-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.gitkit = FakeGitkit(self.tmp)
        patcher = mock.patch("grading.analysis._gitkit", return_value=self.gitkit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_template(self):
        run = runner.create_run(self.submission, self.template)
        with mock.patch("grading.llm.grade_criterion", side_effect=fake_grade) as grade:
            run = runner.execute_run(run.pk)
        return run, {r.analysis_level: r for r in run.results.all()}, grade

    def test_each_level_gets_its_material(self):
        run, by_level, grade = self.run_template()
        self.assertEqual(run.status, GradingRun.DONE)
        self.assertEqual(grade.call_count, 3)
        self.assertEqual(by_level["single_file"].justification, "single_file|main.py|code")
        self.assertIn("file_tree|a/b|2 tracked files", by_level["file_tree"].justification)
        self.assertIn("README.md\npyproject.toml", by_level["file_tree"].justification)
        self.assertEqual(by_level["git_history"].justification, "git_history|a/b|abc123 first commit")
        self.assertEqual(self.gitkit.clones, 1)  # cloned once per run
        self.assertFalse(any(Path(self.tmp).iterdir()))  # and cleaned up

    def test_repository_level_skipped_without_agent(self):
        run, by_level, _ = self.run_template()
        repo = by_level["repository"]
        self.assertTrue(repo.skipped)
        self.assertIsNone(repo.score)
        self.assertIn("agent_available = false", repo.error)
        self.assertIn("1 skipped", run.error)
        self.assertEqual(run.total_score, Decimal("5.00"))

    @override_settings(GRAIDE_CAPABILITIES=WITH_AGENT)
    def test_repository_level_uses_agent_backend(self):
        backend = mock.Mock(side_effect=fake_agent)
        with mock.patch("grading.analysis.agent_backend", return_value=backend):
            run, by_level, _ = self.run_template()
        backend.assert_called_once()
        kwargs = backend.call_args.kwargs
        self.assertEqual(kwargs["model"], "test-model:1b")
        self.assertEqual(Path(kwargs["repo_path"]).name, "b")
        self.assertEqual(by_level["repository"].score, Decimal("7.0"))
        self.assertEqual(by_level["repository"].justification, "agent looked at b")
        self.assertEqual(run.error, "")

    @override_settings(GRAIDE_CAPABILITIES=dict(OLLAMA_ONLY, ollama_levels=["single_file"]))
    def test_disabled_ollama_levels_skip_without_cloning(self):
        run, by_level, _ = self.run_template()
        self.assertTrue(by_level["file_tree"].skipped and by_level["git_history"].skipped)
        self.assertEqual(self.gitkit.clones, 0)
        self.assertEqual(run.status, GradingRun.DONE)

    def test_clone_failure_is_reported_per_criterion(self):
        self.gitkit.clone = mock.Mock(side_effect=RuntimeError("no such repo"))
        run, by_level, _ = self.run_template()
        self.assertIn("Could not clone", by_level["file_tree"].error)
        self.assertIn("Could not clone", by_level["git_history"].error)
        self.assertEqual(self.gitkit.clone.call_count, 1)  # the error is cached
        self.assertEqual(by_level["single_file"].score, Decimal("5.0"))

    def test_support(self):
        self.assertEqual(analysis.support("single_file"), (True, ""))
        self.assertFalse(analysis.support("repository")[0])

    # --- stop ---------------------------------------------------------------

    def test_stop_before_next_criterion(self):
        run = runner.create_run(self.submission, self.template)
        calls = []

        def grade_then_stop(*args, **kwargs):
            calls.append(1)
            runner.request_stop(GradingRun.objects.get(pk=run.pk))
            return fake_grade(*args, **kwargs)

        with mock.patch("grading.llm.grade_criterion", side_effect=grade_then_stop):
            run = runner.execute_run(run.pk)
        self.assertEqual(run.status, GradingRun.STOPPED)
        self.assertEqual(len(calls), 1)
        stopped = [r for r in run.results.all() if r.error == "Not graded: the run was stopped."]
        self.assertEqual(len(stopped), len(AnalysisLevel.values) - 1)

    def test_stop_view(self):
        self.client.force_login(self.user)
        run = runner.create_run(self.submission, self.template)
        r = self.client.post(reverse("grading:run_stop", args=[run.pk]))
        self.assertEqual(r.status_code, 302)
        run.refresh_from_db()
        self.assertEqual((run.status, run.cancel_requested), (GradingRun.STOPPED, True))
        with mock.patch("grading.llm.grade_criterion") as grade:
            runner.execute_run(run.pk)  # a worker starting late does nothing
        grade.assert_not_called()
        self.assertFalse(runner.request_stop(run))  # already finished

    def test_stop_view_owner_only(self):
        other = User.objects.create_user("o@example.org", "a-Long-pass-123")
        self.client.force_login(other)
        run = runner.create_run(self.submission, self.template)
        self.assertEqual(self.client.post(reverse("grading:run_stop", args=[run.pk])).status_code, 404)
        run.refresh_from_db()
        self.assertEqual(run.status, GradingRun.PENDING)


class BuiltinLevelTests(TestCase):
    def test_builtin_template_has_levels(self):
        template = GradingTemplate.objects.builtin().get(builtin_key=builtin.PYTHON_SCIENTIFIC_KEY)
        levels = {c.aspect.split()[0]: c.analysis_level for c in template.criteria.all()}
        self.assertEqual(levels["PY001"], AnalysisLevel.FILE_TREE)
        self.assertEqual(levels["PP002"], AnalysisLevel.SINGLE_FILE)
        self.assertEqual(levels["GH102"], AnalysisLevel.REPOSITORY)

    def test_copy_keeps_levels(self):
        user = User.objects.create_user("c@example.org", "a-Long-pass-123")
        template = GradingTemplate.objects.builtin().first()
        copy = builtin.copy_template(template, user)
        self.assertEqual(list(copy.criteria.values_list("analysis_level", flat=True)),
                         list(template.criteria.values_list("analysis_level", flat=True)))
