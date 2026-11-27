from django.conf import settings
from django.db import models
from django.urls import reverse


class GradingTemplate(models.Model):
    """A reusable grading rubric: a table of RSE code quality aspects."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="grading_templates")
    name = models.CharField(max_length=200)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "template"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("grading:template_edit", args=[self.pk])

    @property
    def total_weight(self):
        return sum(c.weight for c in self.criteria.all())


class Criterion(models.Model):
    """One row of a template table."""

    template = models.ForeignKey(GradingTemplate, on_delete=models.CASCADE, related_name="criteria")
    aspect = models.CharField("RSE code quality aspect", max_length=300)
    llm_prompt = models.TextField("LLM prompt", blank=True)
    comment = models.TextField(blank=True)
    weight = models.DecimalField("weighting", max_digits=6, decimal_places=2, default=1)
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
