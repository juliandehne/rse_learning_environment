"""Tests for code upload and LLM grading (Ollama is always mocked)."""

import io
import json
import shutil
import tempfile
import urllib.error
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from . import llm, repository, runner
from .models import Assignment, Course, Criterion, CriterionResult, GradingRun, GradingTemplate, Submission

User = get_user_model()
MEDIA = tempfile.mkdtemp(prefix="graide-test-media-")

CODE = "def add(a, b):\n    return a + b  # <script>alert(1)</script>\n"


def upload(name="main.py", content=CODE.encode()):
    return SimpleUploadedFile(name, content, content_type="text/plain")


@override_settings(MEDIA_ROOT=MEDIA, GRAIDE_GRADING_SYNC=True, GRAIDE_MAX_UPLOAD_BYTES=1000,
                   OLLAMA_MODEL="test-model:1b")
class UploadAndGradingTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user("t@example.org", "a-Long-pass-123")
        self.other = User.objects.create_user("o@example.org", "a-Long-pass-123")
        self.template = GradingTemplate.objects.create(owner=self.user, name="RSE")
        Criterion.objects.create(template=self.template, aspect="Testing", llm_prompt="tests?", weight=2, position=0)
        Criterion.objects.create(template=self.template, aspect="Docs", llm_prompt="docs?", weight=1, position=1)
        self.course = Course.objects.create(owner=self.user, name="RSE 101", template=self.template)
        self.assignment = Assignment.objects.create(course=self.course, name="Ex 1",
                                                    repository_url="https://github.com/a/b")
        self.client.force_login(self.user)

    def url(self, name, obj=None):
        return reverse(f"grading:{name}", args=[(obj or self.assignment).pk])

    def submit(self, f=None):
        return self.client.post(self.url("submission_upload"), {"file": f or upload()})

    # --- upload ------------------------------------------------------------

    def test_upload_accepted(self):
        r = self.submit()
        self.assertRedirects(r, self.url("assignment_detail") + "?tab=grade")
        s = Submission.objects.get()
        self.assertEqual((s.original_filename, s.uploaded_by, s.size), ("main.py", self.user, len(CODE)))
        self.assertEqual(s.read_text(), CODE)
        self.assertTrue(s.file.name.startswith("submissions/"))

    def test_multiple_submissions_latest_is_default(self):
        self.submit(upload("a.py"))
        self.submit(upload("b.py"))
        r = self.client.get(self.url("assignment_detail") + "?tab=grade")
        latest = Submission.objects.get(original_filename="b.py")
        self.assertEqual(r.context["grade_form"].initial["submission"], latest.pk)

    def test_upload_rejected_too_large(self):
        r = self.submit(upload("big.py", b"x" * 1001))
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "the limit is", status_code=400)
        self.assertFalse(Submission.objects.exists())

    def test_upload_rejected_binary(self):
        for content in (b"\x89PNG\r\n\x1a\n\xff\xfe\x00\x00", b"abc\x00def"):
            r = self.submit(upload("x.bin", content))
            self.assertContains(r, "does not look like a text file", status_code=400)
        self.assertFalse(Submission.objects.exists())

    # --- owner isolation -----------------------------------------------------

    def test_other_user_gets_404(self):
        self.submit()
        sub = Submission.objects.get()
        run = runner.create_run(sub, self.template)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url("assignment_detail")).status_code, 404)
        self.assertEqual(self.submit().status_code, 404)
        r = self.client.post(self.url("grading_start"), {"submission": sub.pk})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get(self.url("run_status", run)).status_code, 404)
        self.assertEqual(Submission.objects.count(), 1)
        self.assertEqual(GradingRun.objects.count(), 1)

    def test_cannot_grade_submission_of_other_assignment(self):
        other_course = Course.objects.create(owner=self.other, name="x", template=None)
        other_assignment = Assignment.objects.create(course=other_course, name="x", repository_url="https://a.b/c")
        foreign = Submission.objects.create(assignment=other_assignment, file=upload(), original_filename="f.py")
        with mock.patch.object(llm, "grade_criterion") as grade:
            self.client.post(self.url("grading_start"), {"submission": foreign.pk})
        grade.assert_not_called()
        self.assertFalse(GradingRun.objects.exists())

    # --- grading -------------------------------------------------------------

    def test_grading_run_weighted_total(self):
        self.submit()
        scores = {"Testing": Decimal("8"), "Docs": Decimal("5")}

        def fake(aspect, llm_prompt, code, filename="", model=None):
            self.assertIn("def add", code)
            self.assertEqual(model, "test-model:1b")
            return {"score": scores[aspect], "justification": f"ok {aspect}", "raw": "{}"}

        with mock.patch.object(llm, "grade_criterion", side_effect=fake) as grade:
            r = self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        self.assertEqual(grade.call_count, 2)
        run = GradingRun.objects.get()
        self.assertRedirects(r, self.url("assignment_detail") + f"?tab=results&run={run.pk}")
        self.assertEqual(run.status, GradingRun.DONE)
        # (8*2 + 5*1) / 3 = 7.00
        self.assertEqual(run.total_score, Decimal("7.00"))
        self.assertEqual(run.total_percent, Decimal("70.00"))
        self.assertEqual((run.template_name, run.model_name), ("RSE", "test-model:1b"))
        self.assertIsNotNone(run.finished)

        page = self.client.get(r.url)
        self.assertContains(page, "7.00 / 10")
        self.assertContains(page, "70.0 %")
        self.assertContains(page, "ok Testing")
        self.assertContains(page, "&lt;script&gt;alert(1)&lt;/script&gt;")  # code is escaped
        self.assertNotContains(page, "<script>alert(1)</script>")

    def test_results_snapshot_survives_template_edit(self):
        self.submit()
        with mock.patch.object(llm, "grade_criterion",
                               return_value={"score": Decimal(6), "justification": "j", "raw": ""}):
            self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        self.template.criteria.update(aspect="renamed", weight=9)
        run = GradingRun.objects.get()
        self.assertEqual([(r.aspect, r.weight) for r in run.results.all()],
                         [("Testing", Decimal(2)), ("Docs", Decimal(1))])

    def test_grading_failures_are_recorded(self):
        self.submit()

        def flaky(aspect, *args, **kwargs):
            if aspect == "Testing":
                raise llm.LLMError("Ollama model “test-model:1b” is not available. Pull it first: "
                                   "ollama pull test-model:1b")
            return {"score": Decimal(4), "justification": "fine", "raw": ""}

        with mock.patch.object(llm, "grade_criterion", side_effect=flaky):
            self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.DONE)
        self.assertEqual(run.total_score, Decimal("4.00"))  # only the scored criterion counts
        self.assertIn("1 of 2 criteria failed", run.error)
        testing = run.results.get(aspect="Testing")
        self.assertIsNone(testing.score)
        self.assertIn("ollama pull test-model:1b", testing.error)

        r = self.client.get(self.url("assignment_detail") + f"?tab=results&run={run.pk}")
        self.assertContains(r, "ollama pull test-model:1b")

    def test_all_criteria_failing_marks_run_failed(self):
        self.submit()
        with mock.patch.object(llm, "grade_criterion", side_effect=RuntimeError("boom")), \
                self.assertLogs("grading.runner", "ERROR"):
            self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.FAILED)
        self.assertIsNone(run.total_score)
        self.assertIn("boom", run.error)
        self.assertEqual(CriterionResult.objects.exclude(error="").count(), 2)

    def test_grading_requires_template_with_criteria(self):
        self.submit()
        self.template.criteria.all().delete()
        with mock.patch.object(llm, "grade_criterion") as grade:
            r = self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        grade.assert_not_called()
        self.assertFalse(GradingRun.objects.exists())
        page = self.client.get(r.url)
        self.assertContains(page, "has no criteria")

    def test_background_thread_is_used_when_not_sync(self):
        self.submit()
        with override_settings(GRAIDE_GRADING_SYNC=False), mock.patch("grading.runner.threading.Thread") as thread:
            self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        thread.return_value.start.assert_called_once()
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.PENDING)
        status = self.client.get(self.url("run_status", run)).json()
        self.assertEqual(status, {"status": "pending", "done": 0, "total": 2})
        page = self.client.get(self.url("assignment_detail") + "?tab=results")
        self.assertContains(page, 'data-active="1"')

    def test_repository_evidence_is_passed_to_criteria(self):
        self.submit()
        evidence = repository.RepositoryEvidence(text="repo evidence", commit="a" * 40,
                                                files=("README.md",), truncated=False)

        def fake(aspect, llm_prompt, code, filename="", model=None, repository_evidence=""):
            self.assertEqual(repository_evidence, "repo evidence")
            return {"score": Decimal(6), "justification": f"ok {aspect}", "raw": "{}"}

        with mock.patch.object(repository, "build_evidence", return_value=evidence) as build, \
                mock.patch.object(llm, "grade_criterion", side_effect=fake) as grade:
            r = self.client.post(self.url("grading_start"), {
                "submission": Submission.objects.get().pk, "include_repository": "on",
            })
        build.assert_called_once_with("https://github.com/a/b")
        self.assertEqual(grade.call_count, 2)
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.DONE)
        self.assertTrue(run.use_repository)
        self.assertEqual(run.repository_url, "https://github.com/a/b")
        self.assertEqual(run.repository_commit, "a" * 40)
        self.assertEqual(run.repository_evidence, "repo evidence")
        self.assertEqual(run.repository_files, ["README.md"])
        page = self.client.get(r.url)
        self.assertContains(page, "aaaaaaaaaaaa")
        self.assertContains(page, "View repository evidence")

    def test_repository_opt_out_never_fetches(self):
        self.submit()
        with mock.patch.object(repository, "build_evidence") as build, \
                mock.patch.object(llm, "grade_criterion",
                                  return_value={"score": Decimal(6), "justification": "ok", "raw": ""}) as grade:
            self.client.post(self.url("grading_start"), {"submission": Submission.objects.get().pk})
        build.assert_not_called()
        run = GradingRun.objects.get()
        self.assertFalse(run.use_repository)
        self.assertEqual(run.repository_evidence, "")
        for call in grade.call_args_list:
            self.assertNotIn("repository_evidence", call.kwargs)

    def test_repository_failure_falls_back_to_upload(self):
        self.submit()
        with mock.patch.object(repository, "build_evidence",
                               side_effect=repository.RepositoryError("repo unavailable")), \
                mock.patch.object(llm, "grade_criterion",
                                  return_value={"score": Decimal(8), "justification": "ok", "raw": ""}) as grade:
            self.client.post(self.url("grading_start"), {
                "submission": Submission.objects.get().pk, "include_repository": "on",
            })
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.DONE)
        self.assertEqual(run.total_score, Decimal("8.00"))
        self.assertEqual(run.repository_error, "repo unavailable")
        self.assertIn("Repository evidence unavailable: repo unavailable", run.error)
        self.assertIn("graded the uploaded file only", run.error)
        for call in grade.call_args_list:
            self.assertNotIn("repository_evidence", call.kwargs)
        page = self.client.get(self.url("assignment_detail") + f"?tab=results&run={run.pk}")
        self.assertContains(page, "Repository evidence unavailable")

    def test_repository_requires_public_github_url(self):
        self.assignment.repository_url = "http://example.com/not-github"
        self.assignment.save()
        self.submit()
        with mock.patch.object(repository, "build_evidence") as build, \
                mock.patch.object(llm, "grade_criterion") as grade:
            r = self.client.post(self.url("grading_start"), {
                "submission": Submission.objects.get().pk, "include_repository": "on",
            })
        self.assertRedirects(r, self.url("assignment_detail") + "?tab=grade")
        build.assert_not_called()
        grade.assert_not_called()
        self.assertFalse(GradingRun.objects.exists())

    def test_repository_grading_works_without_an_upload(self):
        evidence = repository.RepositoryEvidence(text="repo evidence", commit="b" * 40,
                                                 files=("README.md",), truncated=False)

        def fake(aspect, llm_prompt, code, filename="", model=None, repository_evidence=""):
            self.assertEqual(code, "")
            self.assertEqual(filename, "a/b")
            self.assertEqual(repository_evidence, "repo evidence")
            return {"score": Decimal(7), "justification": f"ok {aspect}", "raw": "{}"}

        with mock.patch.object(repository, "build_evidence", return_value=evidence) as build, \
                mock.patch.object(llm, "grade_criterion", side_effect=fake) as grade:
            r = self.client.post(self.url("grading_start_repository"))
        build.assert_called_once_with("https://github.com/a/b")
        self.assertEqual(grade.call_count, 2)
        submission = Submission.objects.get()
        self.assertEqual(submission.source, Submission.SOURCE_REPOSITORY)
        self.assertFalse(submission.file)
        self.assertEqual(submission.original_filename, "a/b")
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.DONE)
        self.assertEqual(run.total_score, Decimal("7.00"))
        self.assertTrue(run.use_repository)
        self.assertEqual(run.repository_evidence, "repo evidence")
        self.assertRedirects(r, self.url("assignment_detail") + f"?tab=results&run={run.pk}")
        page = self.client.get(r.url)
        self.assertContains(page, "Repository: a/b")
        self.assertContains(page, "View repository evidence")

    def test_repository_grading_without_evidence_fails_instead_of_grading_nothing(self):
        with mock.patch.object(repository, "build_evidence",
                               side_effect=repository.RepositoryError("repo unavailable")), \
                mock.patch.object(llm, "grade_criterion") as grade:
            self.client.post(self.url("grading_start_repository"))
        grade.assert_not_called()
        run = GradingRun.objects.get()
        self.assertEqual(run.status, GradingRun.FAILED)
        self.assertIsNone(run.total_score)
        self.assertEqual(run.repository_error, "repo unavailable")
        self.assertIn("there is no uploaded file to grade", run.error)
        page = self.client.get(self.url("assignment_detail") + f"?tab=results&run={run.pk}")
        self.assertContains(page, "There is no uploaded file to grade")

    def test_repository_grading_requires_public_github_url(self):
        self.assignment.repository_url = "http://example.com/not-github"
        self.assignment.save()
        r = self.client.post(self.url("grading_start_repository"))
        self.assertRedirects(r, self.url("assignment_detail") + "?tab=grade")
        self.assertFalse(Submission.objects.exists())
        self.assertFalse(GradingRun.objects.exists())

    def test_grade_tab_offers_repository_without_upload(self):
        page = self.client.get(self.url("assignment_detail") + "?tab=grade")
        self.assertContains(page, "Grade repository")
        self.assertContains(page, "No upload needed")
        self.assertNotContains(page, "No submission yet. Upload a code file first.")
        self.submit()
        page = self.client.get(self.url("assignment_detail") + "?tab=grade")
        self.assertContains(page, "Grade an uploaded file")
        self.assertContains(page, "Start grading")

    def test_repository_submission_forces_evidence_on_upload_form(self):
        submission = Submission.objects.create(
            assignment=self.assignment, source=Submission.SOURCE_REPOSITORY, file=None,
            original_filename="a/b",
        )
        evidence = repository.RepositoryEvidence(text="repo evidence", commit="c" * 40,
                                                 files=("README.md",), truncated=False)

        def fake(aspect, llm_prompt, code, filename="", model=None, repository_evidence=""):
            self.assertEqual(repository_evidence, "repo evidence")
            return {"score": Decimal(6), "justification": "ok", "raw": ""}

        with mock.patch.object(repository, "build_evidence", return_value=evidence) as build, \
                mock.patch.object(llm, "grade_criterion", side_effect=fake):
            self.client.post(self.url("grading_start"), {"submission": submission.pk})
        build.assert_called_once_with("https://github.com/a/b")
        run = GradingRun.objects.get()
        self.assertTrue(run.use_repository)
        self.assertEqual(run.repository_evidence, "repo evidence")

    def test_review_uses_submission_and_questions(self):
        self.submit()

        def fake(prompt, questions, code, filename="", model=None):
            self.assertEqual(prompt, "be concise")
            self.assertEqual(questions, ["Does it handle negatives?", "Any edge cases?"])
            self.assertIn("def add", code)
            self.assertEqual(filename, "main.py")
            self.assertEqual(model, "test-model:1b")
            return {"review": "Looks fine overall.", "raw": "{}"}

        with mock.patch.object(llm, "review_code", side_effect=fake) as review:
            r = self.client.post(self.url("assignment_review"), {
                "submission": Submission.objects.get().pk,
                "prompt": "be concise",
                "questions": "Does it handle negatives?\nAny edge cases?",
            })
        review.assert_called_once()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Looks fine overall.")
        self.assertContains(r, "View reviewed code")

    def test_review_requires_instructions_or_questions(self):
        self.submit()
        with mock.patch.object(llm, "review_code") as review:
            r = self.client.post(self.url("assignment_review"), {
                "submission": Submission.objects.get().pk, "prompt": "", "questions": "",
            })
        review.assert_not_called()
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Add review instructions", status_code=400)

    def test_review_limits_questions(self):
        self.submit()
        with mock.patch.object(llm, "review_code") as review:
            r = self.client.post(self.url("assignment_review"), {
                "submission": Submission.objects.get().pk,
                "questions": "\n".join(f"Question {i}" for i in range(11)),
            })
        review.assert_not_called()
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "at most 10 questions", status_code=400)

    def test_review_rejects_other_users_assignment(self):
        self.submit()
        with mock.patch.object(llm, "review_code") as review:
            self.client.force_login(self.other)
            r = self.client.post(self.url("assignment_review"), {
                "submission": Submission.objects.get().pk, "questions": "Any issues?",
            })
        review.assert_not_called()
        self.assertEqual(r.status_code, 404)

    def test_review_rejects_foreign_submission(self):
        self.submit()
        other_course = Course.objects.create(owner=self.other, name="x", template=None)
        other_assignment = Assignment.objects.create(course=other_course, name="x",
                                                     repository_url="https://a.b/c")
        foreign = Submission.objects.create(assignment=other_assignment, file=upload("f.py"),
                                            original_filename="f.py")
        with mock.patch.object(llm, "review_code") as review:
            r = self.client.post(self.url("assignment_review"), {
                "submission": foreign.pk, "questions": "Any issues?",
            })
        review.assert_not_called()
        self.assertEqual(r.status_code, 400)

    def test_review_records_llm_error(self):
        self.submit()
        with mock.patch.object(llm, "review_code", side_effect=llm.LLMError("Ollama unavailable")):
            r = self.client.post(self.url("assignment_review"), {
                "submission": Submission.objects.get().pk, "questions": "Any issues?",
            })
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Ollama unavailable", status_code=400)

    def test_review_marks_long_code_as_truncated(self):
        long_code = "x" * 2000
        submission = Submission.objects.create(assignment=self.assignment, file=upload("long.py", long_code.encode()),
                                               original_filename="long.py", size=len(long_code), uploaded_by=self.user)
        with override_settings(GRAIDE_MAX_CODE_CHARS=100), mock.patch.object(llm, "review_code") as review:
            review.return_value = {"review": "Truncated review.", "raw": "{}"}
            r = self.client.post(self.url("assignment_review"), {
                "submission": submission.pk, "questions": "Any issues?",
            })
        review.assert_called_once()
        self.assertIn("characters omitted", review.call_args.args[2])
        self.assertContains(r, "shortened before it was sent")
        self.assertContains(r, "Truncated review.")

    # --- smoke ---------------------------------------------------------------

    def test_pages_render(self):
        detail = self.url("assignment_detail")
        self.assertContains(self.client.get(detail), "Drop a file here")  # no runs -> submission tab
        self.assertContains(self.client.get(detail + "?tab=review"), "Ask the LLM")
        self.submit()
        self.assertContains(self.client.get(detail + "?tab=grade"), "Start grading")
        self.assertContains(self.client.get(detail + "?tab=results"), "No grading runs yet")
        self.assertContains(self.client.get(reverse("grading:course_detail", args=[self.course.pk])), detail)
        self.assertContains(self.client.get(reverse("grading:dashboard")), detail)
        self.course.template = None
        self.course.save()
        self.assertContains(self.client.get(detail + "?tab=grade"), "no grading template")


class LLMClientTests(SimpleTestCase):
    """The Ollama client itself, with urlopen mocked."""

    def _response(self, content):
        body = json.dumps({"message": {"role": "assistant", "content": content}}).encode()
        cm = mock.MagicMock()
        cm.__enter__.return_value = io.BytesIO(body)
        return cm

    @override_settings(OLLAMA_URL="http://ollama.test:11434/", OLLAMA_MODEL="m:1b")
    def test_chat_request_and_parse(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._response('{"score": 12, "justification": " good "}')) as urlopen:
            result = llm.grade_criterion("Testing", "Are there tests?", "print(1)", "a.py")
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "http://ollama.test:11434/api/chat")
        body = json.loads(req.data)
        self.assertEqual((body["model"], body["stream"]), ("m:1b", False))
        self.assertEqual(body["format"]["required"], ["score", "justification"])
        self.assertIn("Are there tests?", body["messages"][1]["content"])
        self.assertEqual(result["score"], Decimal("10.0"))  # clamped
        self.assertEqual(result["justification"], "good")

    def test_parse_tolerates_code_fences_and_rejects_garbage(self):
        self.assertEqual(llm.parse_grade('```json\n{"score": 7.25, "justification": "x"}\n```'),
                         (Decimal("7.2"), "x"))
        with self.assertRaisesMessage(llm.LLMError, "valid JSON"):
            llm.parse_grade("I think it is fine.")
        with self.assertRaisesMessage(llm.LLMError, "score"):
            llm.parse_grade('{"justification": "no score"}')

    @override_settings(OLLAMA_MODEL="m:1b")
    def test_missing_model_and_server_down(self):
        missing = urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b'{"error": "model \\"m:1b\\" not found"}'))
        with mock.patch("urllib.request.urlopen", side_effect=missing):
            with self.assertRaisesMessage(llm.LLMError, "ollama pull m:1b"):
                llm.chat([])
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError(ConnectionRefusedError())):
            with self.assertRaisesMessage(llm.LLMError, "Cannot reach Ollama"):
                llm.chat([])
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError()):
            with self.assertRaisesMessage(llm.LLMError, "did not answer"):
                llm.chat([])

    @override_settings(OLLAMA_URL="http://ollama.test:11434/", OLLAMA_MODEL="m:1b")
    def test_review_request_and_parse(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._response('{"review": " looks fine "}')) as urlopen:
            result = llm.review_code("be concise", ["q1", "q2"], "print(1)", "a.py")
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "http://ollama.test:11434/api/chat")
        body = json.loads(req.data)
        self.assertEqual((body["model"], body["stream"]), ("m:1b", False))
        self.assertEqual(body["format"]["required"], ["review"])
        self.assertIn("be concise", body["messages"][1]["content"])
        self.assertIn("- q1", body["messages"][1]["content"])
        self.assertEqual(result["review"], "looks fine")

    def test_parse_review_tolerates_code_fences_and_rejects_garbage(self):
        self.assertEqual(llm.parse_review('```json\n{"review": " good "}\n```'), "good")
        with self.assertRaisesMessage(llm.LLMError, "valid JSON"):
            llm.parse_review("This looks fine to me.")
        with self.assertRaisesMessage(llm.LLMError, "review text"):
            llm.parse_review('{"summary": "missing review"}')

    def test_build_messages_includes_repository_evidence(self):
        messages = llm.build_messages("Testing", "tests?", "print(1)", "a.py", "repo evidence")
        self.assertIn("Repository evidence:", messages[1]["content"])
        self.assertIn("repo evidence", messages[1]["content"])

    def test_build_review_messages_accepts_string_questions(self):
        messages = llm.build_review_messages("", "q1\n\nq2", "print(1)")
        self.assertIn("- q1", messages[1]["content"])
        self.assertIn("- q2", messages[1]["content"])

    @override_settings(GRAIDE_MAX_CODE_CHARS=100)
    def test_truncate_code(self):
        code = "a" * 70 + "b" * 70
        short, truncated = llm.truncate_code(code)
        self.assertTrue(truncated)
        self.assertTrue(short.startswith("a" * 66) and short.endswith("b" * 34))
        self.assertIn("40 characters omitted", short)
        self.assertEqual(llm.truncate_code("x"), ("x", False))
