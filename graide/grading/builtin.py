"""Built-in grading templates that are loaded automatically for every installation.

The "Python Scientific Code" template is built from ``graide/criteria.db`` (see
``README_criteria.md``): one criterion per row of the ``criteria`` table, i.e. the
Scientific-Python ``sp-repo-review`` checks (PY, PP, PC, GH, MY, RF, RTD).

Loading is idempotent: the template is identified by ``builtin_key``, and its
rows are rebuilt from the database on every load, so edits to ``criteria.db``
show up after the next ``migrate`` or ``manage.py load_builtin_templates``.
"""

import sqlite3
from pathlib import Path

from django.conf import settings
from django.db import transaction

PYTHON_SCIENTIFIC_KEY = "python-scientific-code"
PYTHON_SCIENTIFIC_NAME = "Python Scientific Code"

CATEGORY_LABELS = {
    "general": "General",
    "pyproject": "pyproject.toml",
    "pre-commit": "pre-commit",
    "github": "GitHub Actions",
    "mypy": "mypy",
    "ruff": "Ruff",
    "rtd": "Read the Docs",
}


# Analysis level per check code. Existence checks need only the file listing; checks
# that read one config file are single-file checks; checks that need several files
# at once (a setting that may live in one of several files, all workflow files)
# need the whole repository, i.e. an agent backend.
FILE_TREE_CODES = {"PY001", "PY002", "PY003", "PY004", "PY005", "PY006", "PY008",
                   "GH100", "GH200", "RTD100"}
REPOSITORY_CODES = {"PY007", "MY100", "RF001",
                    "GH101", "GH102", "GH103", "GH104", "GH105", "GH211"}


def analysis_level_for(name):
    """Analysis level of a criteria.db row, from the check code at the start of its name."""
    from .models import AnalysisLevel

    code = (name or "").split(" ", 1)[0]
    if code in FILE_TREE_CODES:
        return AnalysisLevel.FILE_TREE
    if code in REPOSITORY_CODES:
        return AnalysisLevel.REPOSITORY
    return AnalysisLevel.SINGLE_FILE


def criteria_db_path():
    return Path(getattr(settings, "GRAIDE_CRITERIA_DB", settings.BASE_DIR / "criteria.db"))


def read_criteria(db_path=None):
    """Return the rows of the criteria table in id order, as dicts."""
    db_path = Path(db_path or criteria_db_path())
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        con.row_factory = sqlite3.Row
        # "def" is an SQL keyword and has to be quoted (README_criteria.md).
        rows = con.execute(
            'SELECT id, category, name, "def" AS definition, prompt_example FROM criteria ORDER BY id'
        ).fetchall()
    finally:
        con.close()
    return [dict(r) for r in rows]


def _comment(row):
    label = CATEGORY_LABELS.get(row["category"], row["category"] or "")
    definition = (row["definition"] or "").strip()
    return f"[{label}] {definition}" if label else definition


@transaction.atomic
def load_python_scientific_template(db_path=None):
    """Create or refresh the built-in template. Returns (template, number_of_criteria)."""
    from .models import Criterion, GradingTemplate

    rows = read_criteria(db_path)
    template, _ = GradingTemplate.objects.update_or_create(
        builtin_key=PYTHON_SCIENTIFIC_KEY,
        defaults={"name": PYTHON_SCIENTIFIC_NAME, "owner": None},
    )
    template.criteria.all().delete()
    Criterion.objects.bulk_create(
        Criterion(
            template=template,
            aspect=(row["name"] or "")[:300],
            llm_prompt=row["prompt_example"] or "",
            comment=_comment(row),
            weight=1,
            analysis_level=analysis_level_for(row["name"]),
            position=i,
        )
        for i, row in enumerate(rows)
    )
    return template, len(rows)


def load_builtin_templates(verbosity=1, stdout=None):
    path = criteria_db_path()
    if not path.exists():
        if verbosity and stdout:
            stdout.write(f"graide: {path} not found, built-in templates not loaded.\n")
        return []
    template, n = load_python_scientific_template(path)
    if verbosity and stdout:
        stdout.write(f"graide: built-in template '{template.name}' loaded with {n} criteria.\n")
    return [template]


def copy_template(template, owner):
    """Copy a template (typically a built-in one) into ``owner``'s own templates."""
    from .models import Criterion, GradingTemplate

    with transaction.atomic():
        copy = GradingTemplate.objects.create(owner=owner, name=f"{template.name} (copy)")
        Criterion.objects.bulk_create(
            Criterion(template=copy, aspect=c.aspect, llm_prompt=c.llm_prompt, comment=c.comment,
                      weight=c.weight, analysis_level=c.analysis_level, position=c.position)
            for c in template.criteria.all()
        )
    return copy
