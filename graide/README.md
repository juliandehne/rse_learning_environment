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

## Built-in template: Python Scientific Code

Every installation gets a read-only template **Python Scientific Code**, loaded
automatically after each `manage.py migrate` from `criteria.db` (see
[README_criteria.md](README_criteria.md)): one row per Scientific-Python
repo-review check (PY, PP, PC, GH, MY, RF, RTD; 63 rows). Mapping: `name` →
aspect, `prompt_example` → LLM prompt, `[category] def` → comment, weight 1.

- It shows on the dashboard under *Built-in templates* and can be selected for
  any course. To adapt it, use **Copy to my templates**.
- After editing `criteria.db`, refresh it with `python manage.py load_builtin_templates`
  (or just run `migrate`). The path can be overridden with the `GRAIDE_CRITERIA_DB` setting.
- Each criterion has an **analysis level** (column in the template table), set
  from its check code: existence checks (PY001–PY006, PY008, GH100, GH200, RTD100)
  are *file tree*; checks that read one config file (PP, PC, MY101+, RF002+,
  GH210, GH212, RTD101+) are *single file*; checks that need several files
  together (PY007, MY100, RF001, GH101–GH105, GH211) are *whole repository*,
  so they are skipped unless an agent backend is configured.
- The model is told to answer PASS with 10 and FAIL with 0.

## Built-in template: Recursion: Deep Sum (showcase)

A second built-in template is read from a Markdown file,
[code_snippets/idea01-recursion/template.md](code_snippets/idea01-recursion/template.md).
The file has an H1 title and one table `Aspect | Level | Weight | LLM prompt | Comment`,
and each row becomes one criterion. Further Markdown templates are registered in
`MARKDOWN_TEMPLATES` in `grading/builtin.py`.

Its nine criteria cover all four analysis levels:

| Level | Criteria |
|-------|----------|
| single file | base cases, progress toward the base case, return values propagated, no global state, input not mutated, explicit type checks |
| repository | tricky edge cases (needs execution) |
| file tree | tests are included |
| git history | developed in small steps |

The matching example assignment, with the student task, reference tests and two
example submissions, is in
[code_snippets/idea01-recursion/assignment.md](code_snippets/idea01-recursion/assignment.md).
To set it up for a user:

```bash
python manage.py load_showcase --user teacher@example.org
```

This creates the course *Showcase: Recursion* and the assignment *Deep Sum of a
Nested List*. The assignment repository is
[rse_learning_environment](https://github.com/juliandehne/rse_learning_environment),
and `reference_solution.py` and `flawed_solution.py` are uploaded as submissions.
Running the command again changes nothing.

## Analysis levels

Every criterion is analysed along one of four paths:

| Level              | Material sent for the criterion                        | Analysed by                  |
|--------------------|--------------------------------------------------------|------------------------------|
| `git_history`      | commit history of the assignment repository            | Ollama, one prompt           |
| `file_tree`        | list of all tracked files of the assignment repository | Ollama, one prompt           |
| `single_file`      | the uploaded submission file                           | Ollama, one prompt           |
| `repository`       | the whole cloned repository                            | an agent backend, if enabled |

The repository-level paths use `github.py`: the assignment's repository link is
cloned once per run, and only if a criterion needs it. The clone is deleted
when the run ends. A failing clone (private repo, no `git`) shows as an error
on those criteria only. Long material is shortened to `GRAIDE_MAX_CONTEXT_CHARS`.

What is available is set in [`config/capabilities.toml`](config/capabilities.toml)
(another file can be given with `GRAIDE_CAPABILITIES_FILE`):

```toml
agent_available = false   # is an agent-like system available for whole repositories?
agent_backend = ""        # dotted path: backend(aspect=, llm_prompt=, repo_path=, model=)
ollama_levels = ["single_file", "file_tree", "git_history"]
```

Criteria at an unavailable level are shown as *skipped*, with the reason, and
don't count towards the total. A run still needs an uploaded submission, even
if all its criteria are repository-level.

- Single-file criteria are graded against the uploaded file. The built-in
  template's config checks (for example "Open pyproject.toml") therefore fit
  only if that file is the one uploaded.

## Code upload and LLM grading (Ollama)

Each assignment has a page (`/assignments/<id>/`) with three tabs:

- **Submission:** drag and drop a code file, or click to browse. It must be a UTF-8
  text file up to `GRAIDE_MAX_UPLOAD_BYTES`. Files go to `media/submissions/`,
  which is not committed. An assignment can have many submissions.
- **Grade:** pick a submission (the latest is the default) and click *Start grading*.
  The course needs a template with at least one criterion. For every criterion,
  graide sends the aspect, the LLM prompt and the code to a local
  [Ollama](https://ollama.com) server (`/api/chat` with a JSON schema) and asks for
  `{"score": 0-10, "justification": "..."}`. The calls run in a background thread,
  and the Results tab refreshes itself until the run is finished.
- **Results:** one table per run with aspect, weight, score and justification (and
  any per-criterion error), plus the weighted total `sum(score·weight)/sum(weight)`
  out of 10 and as a percentage. You can also view the submitted code there, and
  past runs are listed. Criteria are copied into the run, so later template edits
  don't change old results.

Setup:

```bash
ollama pull llama3.1:8b          # or any other model; then set OLLAMA_MODEL
python manage.py migrate
python manage.py runserver
```

| Variable                  | Default                  | Meaning                                      |
|---------------------------|--------------------------|----------------------------------------------|
| `OLLAMA_URL`              | `http://127.0.0.1:11434` | Ollama server                                |
| `OLLAMA_MODEL`            | `llama3.1:8b`            | model used for grading                       |
| `OLLAMA_TIMEOUT`          | `300`                    | seconds per criterion call                   |
| `OLLAMA_NUM_CTX`          | `8192`                   | context window requested from Ollama         |
| `GRAIDE_MAX_UPLOAD_BYTES` | `1048576` (1 MB)         | upload size limit                            |
| `GRAIDE_MAX_CONTEXT_CHARS`| `16000`                  | longer material is shortened (head + tail)   |
| `GRAIDE_CAPABILITIES_FILE`| `config/capabilities.toml` | analysis capabilities (see above)          |
| `GRAIDE_GRADING_SYNC`     | `0`                      | `1` runs grading inline, without a thread    |

If Ollama is not running or the model is missing, the failing criteria show an
error that says what to do (for example `ollama pull <model>`).
In DEBUG mode Django also serves `media/` itself. That URL has no access control,
so the app never links to it; code is shown through the owner-checked page.
While a run is pending or running, the Results tab has a **Stop grading** button.
The run is marked *stopped* at once. The worker finishes the Ollama call that is
in flight, and the remaining criteria are marked as not graded. The total covers
only the criteria that were scored.

The background thread lives in the web process. A run that is still going when
the server restarts stays at *running*. Stop it with the button and start a new run.

## Layout

- `accounts/` – email-based custom user model, sign-up view
- `grading/` – models `GradingTemplate`, `Criterion` (a table row), `Course`, `Assignment`, `Submission`, `GradingRun`, `CriterionResult`; `llm.py` (Ollama client), `runner.py` (background grading)
- `templates/` – HTML pages
- `config/` – Django project settings and URLs
