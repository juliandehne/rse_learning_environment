from django.conf import settings
from django.db import models
from django.urls import reverse


class GradingTemplateQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The user's own templates plus all built-in ones."""
        return self.filter(models.Q(owner=user) | models.Q(owner__isnull=True))

    def builtin(self):
        return self.filter(owner__isnull=True)


class GradingTemplate(models.Model):
    """A reusable grading rubric: a table of RSE code quality aspects."""

    # owner is NULL for built-in templates, which every user can see and copy but not edit.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="grading_templates",
                              null=True, blank=True)
    builtin_key = models.CharField(max_length=100, unique=True, null=True, blank=True, editable=False,
                                   help_text="Stable key of a built-in template, set by the loader.")
    name = models.CharField(max_length=200)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    objects = GradingTemplateQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = "template"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("grading:template_edit", args=[self.pk])

    @property
    def is_builtin(self):
        return self.owner_id is None

    @property
    def total_weight(self):
        return sum(c.weight for c in self.criteria.all())


class AnalysisLevel(models.TextChoices):
    """On which material a criterion is assessed."""

    GIT_HISTORY = "git_history", "git history"
    FILE_TREE = "file_tree", "file tree"
    SINGLE_FILE = "single_file", "single file"
    REPOSITORY = "repository", "whole repository"


class Criterion(models.Model):
    """One row of a template table."""

    template = models.ForeignKey(GradingTemplate, on_delete=models.CASCADE, related_name="criteria")
    aspect = models.CharField("RSE code quality aspect", max_length=300)
    llm_prompt = models.TextField("LLM prompt", blank=True)
    comment = models.TextField(blank=True)
    weight = models.DecimalField("weighting", max_digits=6, decimal_places=2, default=1)
    analysis_level = models.CharField("analysis level", max_length=20, choices=AnalysisLevel.choices,
                                      default=AnalysisLevel.SINGLE_FILE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.aspect


class Course(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="courses")
    name = models.CharField(max_length=200)
    template = models.ForeignKey(
        GradingTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="courses",
        help_text="The grading template used for this course's assignments.",
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("grading:course_detail", args=[self.pk])


class Assignment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="assignments")
    name = models.CharField(max_length=200)
    repository_url = models.URLField("repository link", max_length=500)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.name


def submission_upload_to(instance, filename):
    return f"submissions/assignment_{instance.assignment_id}/{filename}"


class Submission(models.Model):
    """One uploaded code file or repository snapshot for an assignment."""

    SOURCE_UPLOAD = "upload"
    SOURCE_REPOSITORY = "repository"
    SOURCE_CHOICES = [(SOURCE_UPLOAD, "uploaded file"), (SOURCE_REPOSITORY, "GitHub repository")]

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default=SOURCE_UPLOAD)
    file = models.FileField(upload_to=submission_upload_to, max_length=500, blank=True, null=True)
    original_filename = models.CharField(max_length=255)
    size = models.PositiveIntegerField(default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name="submissions")

    class Meta:
        ordering = ["-uploaded_at", "-pk"]

    def __str__(self):
        return self.original_filename

    @property
    def is_repository(self):
        return self.source == self.SOURCE_REPOSITORY

    def read_text(self):
        """The uploaded file as text; repository snapshots have no uploaded file."""
        if not self.file:
            return ""
        with self.file.open("rb") as fh:
            return fh.read().decode("utf-8", errors="replace")


class GradingRun(models.Model):
    """One LLM grading pass over a submission. Criteria are snapshotted into CriterionResult rows."""

    PENDING, RUNNING, DONE, FAILED, STOPPED = "pending", "running", "done", "failed", "stopped"
    STATUS_CHOICES = [(PENDING, "pending"), (RUNNING, "running"), (DONE, "done"), (FAILED, "failed"),
                      (STOPPED, "stopped")]

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="runs")
    template_name = models.CharField(max_length=200)
    model_name = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    error = models.TextField(blank=True)
    code_truncated = models.BooleanField(default=False)
    cancel_requested = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    total_score = models.DecimalField("weighted total (0-10)", max_digits=5, decimal_places=2,
                                       null=True, blank=True)
    use_repository = models.BooleanField(default=False)
    repository_url = models.URLField(max_length=500, blank=True)
    repository_commit = models.CharField(max_length=40, blank=True)
    repository_error = models.TextField(blank=True)
    repository_evidence = models.TextField(blank=True)
    repository_truncated = models.BooleanField(default=False)
    repository_files = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-created", "-pk"]

    def __str__(self):
        return f"Run {self.pk} on {self.submission}"

    @property
    def is_active(self):
        return self.status in (self.PENDING, self.RUNNING)

    @property
    def total_percent(self):
        return None if self.total_score is None else self.total_score * 10


class CriterionResult(models.Model):
    """The LLM's verdict on one criterion. Criterion fields are copied so template edits don't rewrite history."""

    run = models.ForeignKey(GradingRun, on_delete=models.CASCADE, related_name="results")
    position = models.PositiveIntegerField(default=0)
    aspect = models.CharField(max_length=300)
    llm_prompt = models.TextField(blank=True)
    weight = models.DecimalField(max_digits=6, decimal_places=2)
    analysis_level = models.CharField(max_length=20, choices=AnalysisLevel.choices,
                                      default=AnalysisLevel.SINGLE_FILE)
    # Set when the criterion was not graded on purpose (level not supported, run stopped); see `error` for why.
    skipped = models.BooleanField(default=False)
    score = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    justification = models.TextField(blank=True)
    raw_response = models.TextField(blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.aspect
