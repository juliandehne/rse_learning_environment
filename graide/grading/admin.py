from django.contrib import admin

from .models import Assignment, Course, Criterion, GradingTemplate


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
