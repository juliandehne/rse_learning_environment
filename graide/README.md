# graide

A small Django web app for grading RSE assignments.

- **Accounts:** users self-register and log in with email + password.
- **Templates:** a grading template is an editable table with one row per
  *RSE code quality aspect*, plus an *LLM prompt*, a *comment* and a
  *weighting*. Rows can be added, edited and deleted in the browser.
- **Courses:** a course has a name and (optionally) one of your templates.
- **Assignments:** an assignment is a database entry with a name, a public
  HTTPS GitHub repository link and the course it belongs to.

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
| `repository`       | the whole cloned repository                            | CrewAI agent using Ollama    |

The repository-level paths use `github.py`: the assignment's repository link is
cloned once per run, and only if a criterion needs it. The clone is deleted
when the run ends. A failing clone (private repo, no `git`) shows as an error
on those criteria only. Long material is shortened to `GRAIDE_MAX_CONTEXT_CHARS`.

The `repository` level uses a CrewAI agent with four tools: `list_directory`,
`read_file`, `grep` and `git_log`. Tools are sandboxed to the temporary clone;
`.git` internals, symlinks and dependency folders are hidden, and output is
bounded. Graide creates one crew per criterion, connects it to Ollama through
the OpenAI-compatible `/v1` endpoint using the bare `OLLAMA_MODEL` tag, and asks
for the same JSON grade shape as the one-shot prompts. `run_tests` is not
enabled; add a containerised tool before grading criteria that require code
execution.

What is available is set in [`config/capabilities.toml`](config/capabilities.toml)
(another file can be given with `GRAIDE_CAPABILITIES_FILE`):

```toml
agent_available = true                   # enable whole-repository grading
agent_backend = "grading.agent.backend"  # dotted path: backend(aspect=, llm_prompt=, repo_path=, model=)
ollama_levels = ["single_file", "file_tree", "git_history"]
```

Criteria at an unavailable level are shown as *skipped*, with the reason, and
don't count towards the total. Use *Grade repository* to run without an upload;
repository-only runs fail if evidence cannot be read.

- Single-file criteria are graded against the uploaded file. The built-in
  template's config checks (for example "Open pyproject.toml") therefore fit
  only if that file is the one uploaded.

## Code upload and LLM grading (Ollama)

Each assignment has a page (`/assignments/<id>/`) with four tabs:

- **Submission:** drag and drop a code file, or click to browse. It must be a UTF-8
  text file up to `GRAIDE_MAX_UPLOAD_BYTES`. Files go to `media/submissions/`,
  which is not committed. An assignment can have many submissions.
- **Grade:** click *Grade repository* to grade the assignment's GitHub URL without
  uploading anything, or pick an uploaded submission (the latest is the default)
  and click *Start grading*. The course needs a template with at least one
  criterion. When grading an upload you can opt in to *Include repository
  evidence* to add bounded GitHub history and file content to each criterion.
  For every criterion, graide sends the aspect, the LLM prompt, the code (when
  present) and repository evidence to a local [Ollama](https://ollama.com) server
  (`/api/chat` with a JSON schema) and asks for
  `{"score": 0-10, "justification": "..."}`. The calls run in a background thread,
  and the Results tab refreshes itself until the run is finished.
- **Review:** ask the local model about one uploaded submission. Enter review
  instructions, questions (one per line), or both; graide sends the code and your
  questions to `/api/chat` and shows the returned review. This is a single call and
  is not stored as a grading run.
- **Results:** one table per run with aspect, analysis level, weight, score and
  justification (and any per-criterion error), plus the weighted total `sum(score·weight)/sum(weight)`
  out of 10 and as a percentage. You can also view the submitted code there, and
  past runs are listed. Criteria are copied into the run, so later template edits
  don't change old results.

Setup:

```bash
python3.12 -m venv .venv         # CrewAI 1.15 requires Python >=3.10,<3.14
source .venv/bin/activate
pip install -r requirements.txt
git --version                    # required for optional repository evidence
ollama pull qwen2.5:7b-instruct  # or any other model; then set OLLAMA_MODEL
python manage.py migrate
python manage.py runserver
```

| Variable                  | Default                  | Meaning                                      |
|---------------------------|--------------------------|----------------------------------------------|
| `OLLAMA_URL`              | `http://127.0.0.1:11434` | Ollama server                                |
| `OLLAMA_MODEL`            | `qwen2.5:7b-instruct`    | model used for grading                       |
| `OLLAMA_TIMEOUT`          | `300`                    | seconds per criterion call                   |
| `OLLAMA_NUM_CTX`          | `8192`                   | context window requested from Ollama         |
| `GRAIDE_AGENT_MAX_ITER`   | `15`                     | maximum tool steps per repository criterion  |
| `GRAIDE_MAX_UPLOAD_BYTES` | `1048576` (1 MB)         | upload size limit                            |
| `GRAIDE_MAX_CONTEXT_CHARS`| `16000`                  | longer material is shortened (head + tail)   |
| `GRAIDE_CAPABILITIES_FILE`| `config/capabilities.toml` | analysis capabilities (see above)          |
| `GRAIDE_GRADING_SYNC`     | `0`                      | `1` runs grading inline, without a thread    |
| `GITHUB_HOSTS`            | `github.com`             | comma-separated allowed GitHub hosts         |
| `GIT_EXECUTABLE`          | `git`                    | git command used for repository evidence     |
| `GIT_CLONE_TIMEOUT`       | `120`                    | seconds allowed for `git clone`              |
| `GIT_COMMAND_TIMEOUT`     | `30`                     | seconds per git metadata command             |
| `GRAIDE_REPO_MAX_COMMITS` | `50`                     | commits and clone depth included             |
| `GRAIDE_REPO_MAX_FILES`   | `10`                     | tracked files included                       |
| `GRAIDE_REPO_FILE_CHARS`  | `2000`                   | characters per included file                 |
| `GRAIDE_REPO_EVIDENCE_CHARS` | `8000`                | total repository evidence sent to the model  |
| `GRAIDE_REPO_TEMP_ROOT`   | system temp              | parent directory for short-lived checkouts   |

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

## Repository evidence

Assignment repository links are validated as public HTTPS GitHub URLs of the form
`https://github.com/owner/repo`. On the Grade tab, *Grade repository* runs the
model on the repository alone with no upload. For uploaded submissions,
*Include repository evidence* is opt-in. Either way, graide clones the repository
with a bounded depth, records the commit SHA, reads a deterministic selection of
safe UTF-8 tracked files, formats a shortened commit history, and sends that
evidence to the model. The evidence is part of the same score and weighted total;
nothing is stored after the run except the bounded text and provenance on the
`GradingRun` and a repository-only `Submission` marker.

Binary files, symlinks, secret-like filenames and contributor email addresses are
excluded. Checkouts are temporary and removed even when cloning fails. If an
uploaded file was supplied, a repository failure records an error and grading
falls back to that file; a repository-only run fails instead of grading nothing.
Repository contents and commit messages are sent to your local Ollama server, so
only grade repositories you are comfortable submitting to that model.

## Layout

- `accounts/` – email-based custom user model, sign-up view
- `grading/` – models `GradingTemplate`, `Criterion` (a table row), `Course`, `Assignment`, `Submission`, `GradingRun`, `CriterionResult`; `llm.py` (Ollama client), `agent.py` (CrewAI repository backend), `runner.py` (background grading), `repository.py` (GitHub evidence service)
- `github.py` – bounded git clone/history/file toolkit used by `grading/repository.py`
- `templates/` – HTML pages
- `config/` – Django project settings and URLs
