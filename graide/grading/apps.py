import sys

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _load_builtins(sender, verbosity=1, **kwargs):
    from .builtin import load_builtin_templates

    load_builtin_templates(verbosity=verbosity, stdout=sys.stdout)


class GradingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'grading'

    def ready(self):
        # Auto-load the built-in templates (e.g. "Python Scientific Code") after every migrate.
        post_migrate.connect(_load_builtins, sender=self, dispatch_uid="graide_load_builtin_templates")
