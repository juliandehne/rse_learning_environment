from django.core.management.base import BaseCommand

from grading.builtin import load_builtin_templates


class Command(BaseCommand):
    help = "Create or refresh the built-in grading templates (Python Scientific Code from criteria.db)."

    def handle(self, *args, **options):
        load_builtin_templates(verbosity=max(options["verbosity"], 1), stdout=self.stdout)
