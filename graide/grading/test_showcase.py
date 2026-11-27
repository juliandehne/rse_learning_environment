import tempfile
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from grading.builtin import TemplateFileError, parse_markdown_template
from grading.models import GradingTemplate

MEDIA = tempfile.mkdtemp(prefix="graide-test-media-")

GOOD = """# My Template

Intro text.

| Aspect | Level | Weight | LLM prompt | Comment |
|--------|-------|--------|------------|---------|
| Base cases | single_file | 2 | Are they there? | note |
| Tests | file_tree | 1 | Any tests? | |

Text after the table.
"""


class ParseMarkdownTemplateTests(SimpleTestCase):
    def test_parses_name_and_rows(self):
        name, rows = parse_markdown_template(GOOD)
        self.assertEqual(name, "My Template")
        self.assertEqual([r["aspect"] for r in rows], ["Base cases", "Tests"])
        self.assertEqual(rows[0], {"aspect": "Base cases", "analysis_level": "single_file", "weight": 2,
                                   "llm_prompt": "Are they there?", "comment": "note"})
        self.assertEqual(rows[1]["comment"], "")

    def test_errors(self):
        for text in (GOOD.replace("# My Template", "My Template"),
                     GOOD.replace("| Level |", "| Kind |"),
                     GOOD.replace("single_file", "whole_planet"),
                     GOOD.replace("| note |", "|")):
            with self.subTest(text=text[:80]), self.assertRaises(TemplateFileError):
                parse_markdown_template(text)


class BuiltinRecursionTemplateTests(TestCase):
    def test_loaded_with_all_four_levels(self):
        template = GradingTemplate.objects.get(builtin_key="recursion-deep-sum")
        self.assertEqual(template.name, "Recursion: Deep Sum")
        self.assertIsNone(template.owner)
        levels = list(template.criteria.values_list("analysis_level", flat=True))
        self.assertEqual(len(levels), 9)
        self.assertEqual(set(levels), {"single_file", "file_tree", "git_history", "repository"})


@override_settings(MEDIA_ROOT=MEDIA)
class LoadShowcaseTests(TestCase):
    def test_creates_course_once(self):
        user = get_user_model().objects.create_user("t@example.org", "a-Long-pass-123")
        for _ in range(2):
            call_command("load_showcase", "--user", "T@example.org", stdout=StringIO())
        course = user.courses.get()
        self.assertEqual(course.template.builtin_key, "recursion-deep-sum")
        assignment = course.assignments.get()
        self.assertEqual(assignment.repository_url, "https://github.com/juliandehne/rse_learning_environment")
        self.assertEqual(sorted(s.original_filename for s in assignment.submissions.all()),
                         ["flawed_solution.py", "reference_solution.py"])
        self.assertIn("data.pop(0)", assignment.submissions.get(original_filename="flawed_solution.py").read_text())

    def test_unknown_user(self):
        with self.assertRaises(CommandError):
            call_command("load_showcase", "--user", "nobody@example.org", stdout=StringIO())
