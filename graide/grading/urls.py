from django.urls import path

from . import views

app_name = "grading"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("templates/new/", views.template_create, name="template_create"),
    path("templates/<int:pk>/", views.template_edit, name="template_edit"),
    path("templates/<int:pk>/delete/", views.template_delete, name="template_delete"),
    path("templates/<int:pk>/copy/", views.template_copy, name="template_copy"),
    path("courses/new/", views.course_create, name="course_create"),
    path("courses/<int:pk>/", views.course_detail, name="course_detail"),
    path("courses/<int:pk>/edit/", views.course_edit, name="course_edit"),
    path("courses/<int:pk>/delete/", views.course_delete, name="course_delete"),
    path("assignments/new/", views.assignment_create, name="assignment_create"),
    path("assignments/<int:pk>/", views.assignment_detail, name="assignment_detail"),
    path("assignments/<int:pk>/upload/", views.submission_upload, name="submission_upload"),
    path("assignments/<int:pk>/grade/", views.grading_start, name="grading_start"),
    path("assignments/<int:pk>/grade-repository/", views.grading_start_repository, name="grading_start_repository"),
    path("assignments/<int:pk>/review/", views.assignment_review, name="assignment_review"),
    path("assignments/<int:pk>/delete/", views.assignment_delete, name="assignment_delete"),
    path("runs/<int:pk>/stop/", views.run_stop, name="run_stop"),
    path("runs/<int:pk>/status/", views.run_status, name="run_status"),
]
