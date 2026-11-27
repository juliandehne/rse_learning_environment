# graide

A small Django web app for grading RSE assignments.

- **Accounts:** users self-register and log in with email + password.
- **Templates:** a grading template is an editable table with one row per
  *RSE code quality aspect*, plus an *LLM prompt*, a *comment* and a
  *weighting*. Rows can be added, edited and deleted in the browser.
- **Courses:** a course has a name and (optionally) one of your templates.
- **Assignments:** an assignment is a database entry with a name, a
  repository link and the course it belongs to.

Every user sees only their own templates, courses and assignments.

## Run locally

```bash
cd graide
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser   # optional, for /admin/
python manage.py runserver
```

Open <http://127.0.0.1:8000/>, sign up, and start with *New template*.

Run the tests with `python manage.py test`.

## Configuration

Settings are read from environment variables, with development defaults:

| Variable               | Default                  |
|------------------------|--------------------------|
| `DJANGO_SECRET_KEY`    | an insecure dev key      |
| `DJANGO_DEBUG`         | `1` (set `0` in prod)    |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1`    |

The database is SQLite (`db.sqlite3`, not committed).

## Layout

- `accounts/` – email-based custom user model, sign-up view
- `grading/` – models `GradingTemplate`, `Criterion` (a table row), `Course`, `Assignment`
- `templates/` – HTML pages
- `config/` – Django project settings and URLs
