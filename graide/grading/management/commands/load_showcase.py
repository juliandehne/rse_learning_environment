"""Create the showcase course for the Deep Sum recursion exercise.

    manage.py load_showcase --user teacher@example.org

Creates (or reuses) the course "Showcase: Recursion" owned by the user, graded with the
built-in template "Recursion: Deep Sum", with the assignment "Deep Sum of a Nested List"
(repository: rse_learning_environment). The two example files from
code_snippets/idea01-recursion are uploaded as submissions. Running it again does not
create duplicates.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError

from grading.builtin import MARKDOWN_TEMPLATES, load_markdown_template
from grading.models import Assignment, Course, GradingTemplate, Submission

TEMPLATE_KEY = "recursion-deep-sum"
COURSE_NAME = "Showcase: Recursion"
ASSIGNMENT_NAME = "Deep Sum of a Nested List"
REPOSITORY_URL = "https://github.com/juliandehne/rse_learning_environment"
EXAMPLE_DIR = "code_snippets/idea01-recursion"
EXAMPLE_FILES = ["reference_solution.py", "flawed_solution.py"]


def load_showcase(user):
    """Create or reuse the showcase objects. Returns (course, assignment, number of new submissions)."""
    template = GradingTemplate.objects.filter(builtin_key=TEMPLATE_KEY).first()
    if template is None:
        template, _ = load_markdown_template(TEMPLATE_KEY, settings.BASE_DIR / MARKDOWN_TEMPLATES[TEMPLATE_KEY])
    course, _ = Course.objects.get_or_create(owner=user, name=COURSE_NAME, defaults={"template": template})
    assignment, _ = Assignment.objects.get_or_create(course=course, name=ASSIGNMENT_NAME,
                                                     defaults={"repository_url": REPOSITORY_URL})
    created = 0
    for name in EXAMPLE_FILES:
        if assignment.submissions.filter(original_filename=name).exists():
            continue
        data = (settings.BASE_DIR / EXAMPLE_DIR / name).read_bytes()
        submission = Submission(assignment=assignment, original_filename=name, size=len(data), uploaded_by=user)
        submission.file.save(name, ContentFile(data), save=True)
        created += 1
    return course, assignment, created


class Command(BaseCommand):
    help = "Create the showcase course 'Showcase: Recursion' with the Deep Sum assignment and two example submissions."

    def add_arguments(self, parser):
        parser.add_argument("--user", required=True, help="Email of the user who owns the showcase course.")

    def handle(self, *args, **options):
        user = get_user_model().objects.filter(email__iexact=options["user"]).first()
        if user is None:
            raise CommandError(f"No user with email {options['user']!r}.")
        course, assignment, created = load_showcase(user)
        self.stdout.write(f"graide: course '{course.name}', assignment '{assignment.name}', "
                          f"{created} new submission(s) ({assignment.submissions.count()} in total).")
