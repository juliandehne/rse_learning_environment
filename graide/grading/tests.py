from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Assignment, Course, Criterion, GradingTemplate

User = get_user_model()


def rows_payload(rows, initial=0):
    """Build POST data for the criteria formset (prefix 'rows')."""
    data = {"rows-TOTAL_FORMS": str(len(rows)), "rows-INITIAL_FORMS": str(initial),
            "rows-MIN_NUM_FORMS": "0", "rows-MAX_NUM_FORMS": "1000"}
    for i, row in enumerate(rows):
        for key, value in row.items():
            data[f"rows-{i}-{key}"] = value
    return data


class SignupTests(TestCase):
    def test_self_registration_with_email_logs_in(self):
        r = self.client.post(reverse("signup"), {
            "email": "alice@example.org", "password1": "a-Long-pass-123", "password2": "a-Long-pass-123"})
        self.assertRedirects(r, reverse("grading:dashboard"))
        self.assertTrue(User.objects.filter(email="alice@example.org").exists())
        self.assertEqual(self.client.get(reverse("grading:dashboard")).status_code, 200)

    def test_login_with_email(self):
        User.objects.create_user("bob@example.org", "a-Long-pass-123")
        r = self.client.post(reverse("login"), {"username": "bob@example.org", "password": "a-Long-pass-123"})
        self.assertRedirects(r, reverse("grading:dashboard"))

    def test_dashboard_requires_login(self):
        r = self.client.get(reverse("grading:dashboard"))
        self.assertEqual(r.status_code, 302)


class GradingFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("t@example.org", "a-Long-pass-123")
        self.other = User.objects.create_user("o@example.org", "a-Long-pass-123")
        self.client.force_login(self.user)

    def test_create_template_with_rows_and_skip_blank_extra(self):
        data = {"name": "RSE basics", **rows_payload([
            {"aspect": "Testing", "llm_prompt": "Are there tests?", "comment": "", "weight": "2"},
            {"aspect": "Documentation", "llm_prompt": "Is there a README?", "comment": "c", "weight": "1"},
            {"aspect": "", "llm_prompt": "", "comment": "", "weight": "1"},  # untouched extra row
        ])}
        r = self.client.post(reverse("grading:template_create"), data)
        t = GradingTemplate.objects.get(name="RSE basics")
        self.assertRedirects(r, reverse("grading:template_edit", args=[t.pk]))
        self.assertEqual([c.aspect for c in t.criteria.all()], ["Testing", "Documentation"])
        self.assertEqual(t.total_weight, 3)

    def test_edit_and_delete_rows(self):
        t = GradingTemplate.objects.create(owner=self.user, name="T")
        a = Criterion.objects.create(template=t, aspect="A", weight=1, position=0)
        b = Criterion.objects.create(template=t, aspect="B", weight=1, position=1)
        data = {"name": "T2", **rows_payload([
            {"id": a.pk, "aspect": "A", "weight": "1", "DELETE": "on"},
            {"id": b.pk, "aspect": "B edited", "weight": "4"},
            {"aspect": "C", "llm_prompt": "p", "weight": "1"},
        ], initial=2)}
        self.client.post(reverse("grading:template_edit", args=[t.pk]), data)
        t.refresh_from_db()
        self.assertEqual(t.name, "T2")
        self.assertEqual([(c.aspect, c.position) for c in t.criteria.all()], [("B edited", 0), ("C", 1)])

    def test_cannot_see_other_users_template(self):
        t = GradingTemplate.objects.create(owner=self.other, name="secret")
        self.assertEqual(self.client.get(reverse("grading:template_edit", args=[t.pk])).status_code, 404)

    def test_course_and_assignment(self):
        t = GradingTemplate.objects.create(owner=self.user, name="T")
        self.client.post(reverse("grading:course_create"), {"name": "RSE 101", "template": t.pk})
        course = Course.objects.get(name="RSE 101")
        self.assertEqual(course.template, t)
        r = self.client.post(reverse("grading:assignment_create"), {
            "name": "Exercise 1", "repository_url": "https://github.com/example/repo", "course": course.pk})
        self.assertRedirects(r, reverse("grading:course_detail", args=[course.pk]))
        self.assertEqual(Assignment.objects.get().course, course)

    def test_cannot_attach_assignment_to_other_users_course(self):
        Course.objects.create(owner=self.user, name="mine")
        foreign = Course.objects.create(owner=self.other, name="theirs")
        r = self.client.post(reverse("grading:assignment_create"), {
            "name": "x", "repository_url": "https://github.com/a/b", "course": foreign.pk})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Assignment.objects.exists())

    def test_cannot_use_other_users_template_in_course(self):
        foreign = GradingTemplate.objects.create(owner=self.other, name="theirs")
        self.client.post(reverse("grading:course_create"), {"name": "c", "template": foreign.pk})
        self.assertFalse(Course.objects.exists())
