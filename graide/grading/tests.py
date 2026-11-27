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
        for key, value in {"analysis_level": "single_file", **row}.items():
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


class BuiltinTemplateTests(TestCase):
    """The "Python Scientific Code" template is auto-loaded from criteria.db on migrate."""

    def setUp(self):
        from .builtin import PYTHON_SCIENTIFIC_KEY, read_criteria
        self.rows = read_criteria()
        self.template = GradingTemplate.objects.get(builtin_key=PYTHON_SCIENTIFIC_KEY)
        self.user = get_user_model().objects.create_user(email="b@example.org", password="pw-12345-x")
        self.client.force_login(self.user)

    def test_loaded_from_criteria_db(self):
        self.assertEqual(self.template.name, "Python Scientific Code")
        self.assertIsNone(self.template.owner)
        crit = list(self.template.criteria.all())
        self.assertEqual(len(crit), len(self.rows))
        self.assertGreater(len(crit), 0)
        self.assertEqual(crit[0].aspect, self.rows[0]["name"])
        self.assertEqual(crit[0].llm_prompt, self.rows[0]["prompt_example"])

    def test_loader_is_idempotent(self):
        from .builtin import PYTHON_SCIENTIFIC_KEY, load_python_scientific_template
        load_python_scientific_template()
        load_python_scientific_template()
        self.assertEqual(GradingTemplate.objects.filter(builtin_key=PYTHON_SCIENTIFIC_KEY).count(), 1)
        self.assertEqual(self.template.criteria.count(), len(self.rows))

    def test_visible_read_only_and_copyable(self):
        r = self.client.get(reverse("grading:dashboard"))
        self.assertContains(r, "Python Scientific Code")
        r = self.client.get(reverse("grading:template_edit", args=[self.template.pk]))
        self.assertContains(r, "Copy to my templates")
        self.assertNotContains(r, "Save template")
        r = self.client.post(reverse("grading:template_delete", args=[self.template.pk]))
        self.assertEqual(r.status_code, 404)
        r = self.client.post(reverse("grading:template_copy", args=[self.template.pk]))
        copy = GradingTemplate.objects.get(owner=self.user)
        self.assertRedirects(r, copy.get_absolute_url())
        self.assertEqual(copy.criteria.count(), len(self.rows))

    def test_selectable_for_course(self):
        r = self.client.post(reverse("grading:course_create"), {"name": "RSE 101", "template": self.template.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Course.objects.get(name="RSE 101").template, self.template)
