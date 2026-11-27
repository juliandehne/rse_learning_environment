from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import AssignmentForm, CourseForm, CriterionFormSet, GradingTemplateForm
from .models import Assignment, Course, GradingTemplate


@login_required
def dashboard(request):
    return render(request, "grading/dashboard.html", {
        "templates": GradingTemplate.objects.filter(owner=request.user).prefetch_related("criteria"),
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
    return _save_template(request, get_object_or_404(GradingTemplate, pk=pk, owner=request.user))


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
