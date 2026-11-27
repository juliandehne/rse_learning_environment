from django.contrib import admin

from .models import Assignment, Course, Criterion, CriterionResult, GradingRun, GradingTemplate, Submission


class CriterionInline(admin.TabularInline):
    model = Criterion
    extra = 0


@admin.register(GradingTemplate)
class GradingTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "updated")
    inlines = [CriterionInline]


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "template")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("name", "course", "repository_url", "created")


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("original_filename", "source", "assignment", "size", "uploaded_by", "uploaded_at")
    list_filter = ("assignment__course", "source")


class CriterionResultInline(admin.TabularInline):
    model = CriterionResult
    extra = 0


@admin.register(GradingRun)
class GradingRunAdmin(admin.ModelAdmin):
    list_display = ("pk", "submission", "template_name", "model_name", "status", "total_score",
                    "use_repository", "repository_commit", "created")
    list_filter = ("status", "model_name", "use_repository")
    inlines = [CriterionResultInline]
