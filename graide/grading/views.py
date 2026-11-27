from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import llm, runner
from .builtin import copy_template
from .forms import (AssignmentForm, CodeReviewForm, CourseForm, CriterionFormSet, GradingTemplateForm,
                    StartGradingForm, SubmissionForm)
from .models import Assignment, Course, GradingRun, GradingTemplate, Submission
from .repository import RepositoryError, validate_github_url


@login_required
def dashboard(request):
    return render(request, "grading/dashboard.html", {
        "templates": GradingTemplate.objects.filter(owner=request.user).prefetch_related("criteria"),
        "builtin_templates": GradingTemplate.objects.builtin().prefetch_related("criteria"),
        "courses": Course.objects.filter(owner=request.user).select_related("template"),
        "assignments": Assignment.objects.filter(course__owner=request.user).select_related("course")[:10],
    })


# --- templates -------------------------------------------------------------

def _save_template(request, template):
    form = GradingTemplateForm(request.POST or None, instance=template)
    formset = CriterionFormSet(request.POST or None, instance=template, prefix="rows")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            template = form.save(commit=False)
            template.owner = request.user
            template.save()
            formset.instance = template
            formset.save(commit=False)
            for row in formset.deleted_objects:
                row.delete()
            # Save the remaining rows, numbering them in on-screen order.
            kept = [f for f in formset.forms
                    if f not in formset.deleted_forms and (f.instance.pk or f.has_changed())]
            for position, f in enumerate(kept):
                f.instance.template = template
                f.instance.position = position
                f.instance.save()
        messages.success(request, f"Template “{template.name}” saved.")
        return redirect(template)
    return render(request, "grading/template_form.html", {"form": form, "formset": formset, "template": template})


@login_required
def template_create(request):
    return _save_template(request, GradingTemplate(owner=request.user))


@login_required
def template_edit(request, pk):
    template = get_object_or_404(GradingTemplate.objects.visible_to(request.user), pk=pk)
    if template.is_builtin:
        # Built-in templates are read-only; users copy them to customise.
        return render(request, "grading/template_view.html",
                      {"template": template, "criteria": template.criteria.all()})
    return _save_template(request, template)


@login_required
@require_POST
def template_copy(request, pk):
    source = get_object_or_404(GradingTemplate.objects.visible_to(request.user), pk=pk)
    copy = copy_template(source, request.user)
    messages.success(request, f"Copied “{source.name}” to your templates as “{copy.name}”.")
    return redirect(copy)


@login_required
@require_POST
def template_delete(request, pk):
    get_object_or_404(GradingTemplate, pk=pk, owner=request.user).delete()
    messages.success(request, "Template deleted.")
    return redirect("grading:dashboard")


# --- courses ---------------------------------------------------------------

@login_required
def course_create(request):
    form = CourseForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        course = form.save(commit=False)
        course.owner = request.user
        course.save()
        messages.success(request, f"Course “{course.name}” created.")
        return redirect(course)
    return render(request, "grading/course_form.html", {"form": form})


@login_required
def course_edit(request, pk):
    course = get_object_or_404(Course, pk=pk, owner=request.user)
    form = CourseForm(request.POST or None, instance=course, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Course saved.")
        return redirect(course)
    return render(request, "grading/course_form.html", {"form": form, "course": course})


@login_required
def course_detail(request, pk):
    course = get_object_or_404(Course.objects.select_related("template"), pk=pk, owner=request.user)
    return render(request, "grading/course_detail.html", {"course": course, "assignments": course.assignments.all()})


@login_required
@require_POST
def course_delete(request, pk):
    get_object_or_404(Course, pk=pk, owner=request.user).delete()
    messages.success(request, "Course deleted.")
    return redirect("grading:dashboard")


# --- assignments -----------------------------------------------------------

@login_required
def assignment_create(request):
    if not Course.objects.filter(owner=request.user).exists():
        messages.info(request, "Create a course first; every assignment belongs to a course.")
        return redirect("grading:course_create")
    initial = {"course": request.GET.get("course")} if "course" in request.GET else {}
    form = AssignmentForm(request.POST or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        assignment = form.save()
        messages.success(request, f"Assignment “{assignment.name}” created.")
        return redirect(assignment.course)
    return render(request, "grading/assignment_form.html", {"form": form})


@login_required
@require_POST
def assignment_delete(request, pk):
    assignment = get_object_or_404(Assignment, pk=pk, course__owner=request.user)
    course = assignment.course
    assignment.delete()
    messages.success(request, "Assignment deleted.")
    return redirect(course)


# --- assignment detail: submission / grade / results -----------------------

TABS = ("submission", "grade", "review", "results")


def _assignment_for(request, pk):
    return get_object_or_404(Assignment.objects.select_related("course__template"), pk=pk,
                             course__owner=request.user)


def _detail_url(assignment, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return reverse("grading:assignment_detail", args=[assignment.pk]) + (f"?{query}" if query else "")


def _render_assignment(request, assignment, tab=None, upload_form=None, review_form=None,
                       review_text=None, review_source=None, review_truncated=False, status=200):
    tab = tab or request.GET.get("tab")
    submissions = list(assignment.submissions.select_related("uploaded_by"))
    upload_submissions = [s for s in submissions if not s.is_repository]
    runs = list(GradingRun.objects.filter(submission__assignment=assignment).select_related("submission"))
    if tab not in TABS:
        tab = "results" if runs else "submission"
    template = assignment.course.template
    criteria = list(template.criteria.all()) if template else []

    repository_url, repository_error = "", ""
    try:
        repository_url = validate_github_url(assignment.repository_url)
    except RepositoryError as exc:
        repository_error = str(exc)

    run, code = None, None
    if tab == "results" and runs:
        run_id = request.GET.get("run")
        run = next((r for r in runs if str(r.pk) == run_id), runs[0])
        try:
            code = run.submission.read_text() or None
        except (OSError, ValueError):
            code = None

    return render(request, "grading/assignment_detail.html", {
        "assignment": assignment, "course": assignment.course, "tab": tab,
        "submissions": submissions, "runs": runs, "run": run,
        "repository_url": repository_url, "repository_error": repository_error,
        "results": list(run.results.all()) if run else [], "code": code,
        "template": template, "criteria": criteria,
        "upload_form": upload_form or SubmissionForm(),
        "latest_upload": upload_submissions[0] if upload_submissions else None,
        "grade_form": StartGradingForm(assignment=assignment) if upload_submissions else None,
        "review_form": review_form or (CodeReviewForm(assignment=assignment) if upload_submissions else None),
        "review_text": review_text, "review_source": review_source, "review_truncated": review_truncated,
        "max_upload": settings.GRAIDE_MAX_UPLOAD_BYTES, "model_name": settings.OLLAMA_MODEL,
    }, status=status)


@login_required
def assignment_detail(request, pk):
    return _render_assignment(request, _assignment_for(request, pk))


@login_required
@require_POST
def submission_upload(request, pk):
    assignment = _assignment_for(request, pk)
    form = SubmissionForm(request.POST, request.FILES)
    if not form.is_valid():
        return _render_assignment(request, assignment, tab="submission", upload_form=form, status=400)
    f = form.cleaned_data["file"]
    Submission.objects.create(assignment=assignment, file=f, original_filename=f.name[:255],
                              size=f.size, uploaded_by=request.user)
    messages.success(request, f"Uploaded “{f.name}”.")
    return redirect(_detail_url(assignment, tab="grade"))


@login_required
@require_POST
def grading_start(request, pk):
    assignment = _assignment_for(request, pk)
    template = assignment.course.template
    if template is None or not template.criteria.exists():
        messages.error(request, "This course needs a grading template with at least one criterion before grading.")
        return redirect(_detail_url(assignment, tab="grade"))
    form = StartGradingForm(request.POST, assignment=assignment)
    if not form.is_valid():
        messages.error(request, "Upload a submission first, then choose it for grading.")
        return redirect(_detail_url(assignment, tab="grade"))
    run = runner.create_run(form.cleaned_data["submission"], template,
                            use_repository=form.cleaned_data["include_repository"])
    runner.start_run(run)
    messages.success(request, f"Grading started with {run.model_name}.")
    return redirect(_detail_url(assignment, tab="results", run=run.pk))


@login_required
@require_POST
def grading_start_repository(request, pk):
    assignment = _assignment_for(request, pk)
    template = assignment.course.template
    if template is None or not template.criteria.exists():
        messages.error(request, "This course needs a grading template with at least one criterion before grading.")
        return redirect(_detail_url(assignment, tab="grade"))
    try:
        repository_url = validate_github_url(assignment.repository_url)
    except RepositoryError as exc:
        messages.error(request, str(exc))
        return redirect(_detail_url(assignment, tab="grade"))
    submission = Submission.objects.create(
        assignment=assignment, source=Submission.SOURCE_REPOSITORY, file=None,
        original_filename=repository_url.removeprefix("https://github.com/")[:255],
        size=0, uploaded_by=request.user,
    )
    run = runner.create_run(submission, template, use_repository=True)
    runner.start_run(run)
    messages.success(request, f"Repository grading started with {run.model_name}.")
    return redirect(_detail_url(assignment, tab="results", run=run.pk))


@login_required
@require_POST
def assignment_review(request, pk):
    assignment = _assignment_for(request, pk)
    form = CodeReviewForm(request.POST, assignment=assignment)
    if not form.is_valid():
        return _render_assignment(request, assignment, tab="review", review_form=form, status=400)
    submission = form.cleaned_data["submission"]
    try:
        code, truncated = llm.truncate_code(submission.read_text())
    except (OSError, ValueError) as exc:
        form.add_error(None, f"Could not read the submitted file: {exc}")
        return _render_assignment(request, assignment, tab="review", review_form=form, status=400)
    try:
        review = llm.review_code(form.cleaned_data["prompt"], form.cleaned_data["questions"], code,
                                 filename=submission.original_filename, model=settings.OLLAMA_MODEL)
    except llm.LLMError as exc:
        form.add_error(None, str(exc))
        return _render_assignment(request, assignment, tab="review", review_form=form, status=400)
    return _render_assignment(request, assignment, tab="review", review_text=review["review"],
                              review_source=code, review_truncated=truncated)


@login_required
@require_POST
def run_stop(request, pk):
    run = get_object_or_404(GradingRun.objects.select_related("submission__assignment"), pk=pk,
                            submission__assignment__course__owner=request.user)
    if runner.request_stop(run):
        messages.info(request, f"Run #{run.pk} stopped. The criterion being graded right now still finishes; "
                               "the rest are not graded.")
    else:
        messages.info(request, f"Run #{run.pk} had already finished.")
    return redirect(_detail_url(run.submission.assignment, tab="results", run=run.pk))


@login_required
def run_status(request, pk):
    """Small JSON endpoint polled by the Results tab while a run is active."""
    run = get_object_or_404(GradingRun, pk=pk, submission__assignment__course__owner=request.user)
    results = list(run.results.values_list("score", "error", "skipped"))
    done = sum(1 for score, error, skipped in results if score is not None or error or skipped)
    return JsonResponse({"status": run.status, "done": done, "total": len(results)})
