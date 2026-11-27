# Criteria Database (`criteria.db`)

A small, self-contained **SQLite** database of repository-quality criteria. Each
row is one check: a human-readable definition, a ready-to-use AI prompt that
evaluates it, and the original source code of the check. It is intended as a
reference set of criteria an AI (or a person) can use to grade a code
repository.

Everything is in the single file **`criteria.db`** — no other files are needed.

---

## Quick start

The database has one table, `criteria`, with 63 rows.

**Open it with any SQLite tool**, for example:

- **DB Browser for SQLite** (free GUI): open `criteria.db` and click the
  `criteria` table.
- **Command line** (`sqlite3` ships with most systems):
  ```bash
  sqlite3 criteria.db
  sqlite> .headers on
  sqlite> .mode column
  sqlite> SELECT category, name FROM criteria LIMIT 5;
  ```
- **Python** (standard library, no install needed):
  ```python
  import sqlite3
  conn = sqlite3.connect("criteria.db")
  conn.row_factory = sqlite3.Row
  for r in conn.execute('SELECT category, name, "def", prompt_example FROM criteria'):
      print(r["category"], "-", r["name"])
  ```

---

## Table: `criteria`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | Primary key (auto-increment). |
| `category` | TEXT | The family the check belongs to (e.g. `general`, `pyproject`). |
| `name` | TEXT | Check code + short title, e.g. `PY001 Has a pyproject.toml`. |
| `def` | TEXT | Plain-language definition of what the criterion means. |
| `prompt_example` | TEXT | A ready-to-use prompt an AI can run to evaluate the check against a repository (it asks for a PASS/FAIL verdict). |
| `static_methods_code` | TEXT | The original `check()` method source code that implements the criterion (reference / for re-implementation). |

> **Note:** `def` is a reserved word in SQL and Python, so **quote it** in
> queries: `SELECT "def" FROM criteria;` (double quotes), or `[def]` in some
> tools.

---

## Categories

The 63 criteria are grouped into 7 categories. The first one or two letters of
each check code identify its category.

| Category | Code prefix | Count | What it checks |
|----------|-------------|-------|----------------|
| `general` | `PY` | 8 | Core files and folders exist (pyproject.toml, README, LICENSE, docs, tests, .gitignore, pre-commit, a task runner). |
| `pyproject` | `PP` | 14 | The `pyproject.toml` packaging metadata and the pytest configuration. |
| `pre-commit` | `PC` | 13 | The `.pre-commit-config.yaml` hooks (formatter, linter, type checker, spell checker, etc.). |
| `github` | `GH` | 10 | GitHub Actions workflows and Dependabot configuration. |
| `mypy` | `MY` | 7 | MyPy static type-checking configuration (strict mode, extra error codes). |
| `ruff` | `RF` | 6 | Ruff linter/formatter configuration. |
| `rtd` | `RTD` | 5 | Read the Docs (`.readthedocs.yaml`) configuration. |

List them yourself:
```sql
SELECT category, COUNT(*) FROM criteria GROUP BY category;
```

---

## How to use it to grade a repository

Each row's `prompt_example` is written so it can be handed directly to an AI
assistant, together with access to the target repository. A typical loop:

1. Pick the criteria you care about (all of them, or a category, or specific
   codes).
2. For each one, give the AI the `prompt_example` plus the repository files.
3. Record the AI's PASS / FAIL answer against the `name`.

Example — select everything you need for grading:
```sql
SELECT name, "def", prompt_example
FROM criteria
WHERE category = 'general';
```

Example — get a single check's prompt:
```sql
SELECT prompt_example FROM criteria WHERE name LIKE 'PY001 %';
```

Example — get the reference implementation of a check:
```sql
SELECT static_methods_code FROM criteria WHERE name LIKE 'PY001 %';
```

---

## Where the criteria come from

The criteria are based on the **`sp-repo-review`** plugin from the
Scientific-Python project, which implements the checks in the
[Scientific-Python Development Guide](https://learn.scientific-python.org/development/).

- Guide / check reference: <https://learn.scientific-python.org/development/guides/repo-review/>
- Source of the checks: <https://github.com/scientific-python/cookie> (under `src/sp_repo_review/checks/`)

**Fidelity of `static_methods_code`:** simple checks are reproduced verbatim
from that source; checks that use Python structural pattern matching, class
inheritance, or helper functions/constants are **faithful reconstructions** —
functionally accurate, but exact whitespace, strings, and helper definitions
may differ slightly from the live source. Where a check depends on a helper
function or module constant, it is noted in a comment inside the stored code.
Treat `static_methods_code` as a readable reference, not a drop-in runnable
module. For canonical, runnable code, see the source links above.

---

## At a glance

- **Format:** SQLite 3 (single file, `criteria.db`)
- **Table:** `criteria`
- **Rows:** 63 criteria across 7 categories
- **Columns:** `id`, `category`, `name`, `def`, `prompt_example`, `static_methods_code`
