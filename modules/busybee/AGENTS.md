# AGENTS.md — BusyBee

## Scope — read first
This repository (`rse_learning_environment`) holds several unrelated projects.
BusyBee lives **only** in `modules/busybee/`.
- Work only inside `modules/busybee/`. Run every command below from that folder.
- Do not edit `graide/` (a separate Django app), the `IOSS/` submodule,
  `.images/`, or anything at the repo root.

## Project overview
BusyBee is a web app that helps university students plan their time across
lectures, coursework, part-time work shifts, career opportunities and personal life.

Core idea: don't just display commitments — find free time, flag conflicts and
overload, and recommend when to do tasks.

Status: hackathon prototype, under active development. Prefer simple, working
solutions over abstractions. If something is unclear, ask rather than guess.

Current priorities (in order):
1. Python script that reads/writes events from Google Calendar
2. LLM integration that can read and write calendar data
3. Local prototype combining the two

## Tech stack
- Backend: Python 3.11+, Flask, SQLite
- Frontend: Flask (Jinja) templates + FullCalendar (via CDN)
- Calendar: Google Calendar API (`google-api-python-client`, `google-auth-oauthlib`);
  `.ics` files via `icalendar` for offline use and tests
- LLM: Google Gemini (primary), Groq (fallback), via `app/llm/client.py`
- Tests: pytest with `unit`, `integration` and `smoke` markers
- Out of scope for now: Outlook / Microsoft Graph, Notion

## Setup
```bash
cd modules/busybee
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then fill in keys; never commit .env
```

## Run
```bash
flask --app app run --debug      # http://127.0.0.1:5000
```
(Port 5000 avoids clashing with graide, which uses 8000.)

## Project structure
```
modules/busybee/
├── app/
│   ├── __init__.py        # create_app() factory
│   ├── routes/            # Flask blueprints: calendar, settings, api, assistant
│   ├── services/          # feature logic: free_slots, conflicts, workload
│   ├── integrations/      # google_calendar.py, ics_import.py
│   ├── llm/client.py      # the single LLM wrapper
│   ├── models.py          # SQLite tables
│   ├── templates/         # Jinja + FullCalendar pages
│   └── static/            # css/, js/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── smoke/
│   └── fixtures/          # sample .ics files, fake events
├── AGENTS.md  TESTING.md  README.md
├── requirements.txt  .env.example  pytest.ini  ruff.toml  .gitignore
```
Rules:
- Feature logic lives in `app/services/`, never in routes. Routes only parse
  input, call a service, and return a response.
- Services must not import Flask, so they can be unit-tested directly.
- All external APIs (Google, Gemini, Groq) are called only from
  `app/integrations/` or `app/llm/`.

## How the features work
Hackathon prototype: **two pages only**. Don't add pages, user accounts or
features beyond this list unless asked.

### Page 1 — Calendar (`/`)
- FullCalendar with day / week / month views; **week view is the default**.
- Each event has one category: `lecture`, `coursework`, `work`, `career`,
  `personal`. Each category has a colour **and** a text label/icon.
- Users can add, edit and delete events (modal form).
- Side panel shows, for the visible week:
  - **Free slots** (see rules below)
  - **Conflicts** — any two overlapping events
  - **Overload warning** — any day over the daily limit
- **Assistant box**: user types a request in plain English
  (e.g. "find 2 hours to revise before Friday"). The LLM replies with a
  proposed action; the user must click **Confirm** before anything is saved.

### Page 2 — Settings (`/settings`)
- Scheduling: planning hours, minimum slot length, buffer, daily limit.
- Accessibility: larger text, high contrast, reduced motion.
- Data: "Connect Google Calendar" button and "Import .ics file" upload.
- Settings are stored in SQLite (single user, no login for the prototype).

### Scheduling rules (defaults — editable in Settings)
| Setting | Default |
|---|---|
| Planning hours | 08:00–22:00 |
| Minimum free slot | 30 min |
| Buffer around events | 15 min |
| Daily overload limit | 8 scheduled hours |

- **Free slot** = a gap inside planning hours, after removing events plus the
  buffer either side, that is at least the minimum slot length.
- **Conflict** = two events where one starts before the other ends.
- **Overload** = total scheduled event time in one day > daily limit.
- **Task suggestions**: pick the earliest free slot that fits the duration and
  ends before the deadline. If none fits, say so — never double-book.

### Event data
`id, title, start, end, category, source ("local" | "google" | "ics"), notes`
- Times are stored in UTC and shown in the user's local time (Europe/London).
- `google` events are synced from Google Calendar; `ics` events are imported
  and read-only.

### Assistant (LLM) rules
- The LLM returns **structured JSON**, not free text, for actions:
  `{"action": "create" | "move" | "delete" | "none", "event": {...}, "reason": "..."}`
- The backend rejects any action outside that list.
- **Every `create`, `move` and `delete` needs explicit user confirmation.**
  The flow is always:
  1. The LLM returns a **proposal**. The backend stores it as *pending* with an
     id — it is never executed directly from the LLM response.
  2. The UI shows a confirmation dialog stating exactly what will happen:
     the action, event title, date and time (and old → new time for `move`).
  3. Only when the user clicks **Confirm** does the frontend call
     `POST /assistant/confirm/<proposal_id>`, which performs the change.
     **Cancel** discards the proposal.
- One proposal = one event. Never bundle several changes behind one confirm.
- `delete` and `move` must target an existing event by `id`; if the event
  can't be found or the request is ambiguous ("delete my meeting" with two
  meetings), return `"action": "none"` and ask the user which one.
- Pending proposals expire after 10 minutes and can be confirmed only once.
- Free-slot and conflict maths is done in Python (`app/services/`), **not** by
  the LLM. Give the LLM the computed free slots; let it choose and explain.
- Nothing is written to SQLite or Google Calendar until the user confirms.
- If the LLM call fails or returns invalid JSON, show a friendly error; the
  rest of the page must keep working.

### Accessibility (required, not optional)
- Never use colour alone to convey meaning — always pair it with text or an icon.
- All controls reachable and usable by keyboard, with visible focus outlines.
- Respect `prefers-reduced-motion`; text and high-contrast toggles are CSS
  classes on `<body>`.
- Form inputs have `<label>`s; icon-only buttons have `aria-label`s.

### Not in the prototype
Notifications, user accounts, Outlook/Notion, a separate career tracker,
mobile app, editing recurring events.

## Code conventions
```bash
ruff format .            # auto-format
ruff check . --fix       # lint and auto-fix
```
Both must pass before committing. Ruff is configured in `ruff.toml`
(line length 88, Python 3.11, rules `E`, `F`, `I`, `B`, `UP`). Don't change
the config or add `# noqa` comments without a reason in the PR.

- Python 3.11+, PEP 8, `snake_case` for files, functions and variables;
  `PascalCase` for classes.
- Type hints on every function in `app/services/` and `app/integrations/`.
- Keep functions short and single-purpose; prefer plain functions over classes.
- Use `datetime` objects with time zones (`zoneinfo`) — never naive datetimes
  or time strings in logic.
- Read secrets and config only from environment variables (`.env` via
  `python-dotenv`). Never hardcode keys; never commit `.env` or
  `credentials.json` / `token.json`.
- When adding a dependency, add it to `requirements.txt` with a pinned version.
- Templates: one base template (`base.html`); keep JavaScript small and in
  `app/static/js/`, not inline.
- Comments explain *why*, not *what*. Docstrings on public service functions.

## Tests
```bash
pytest -m unit           # fast, pure logic, no network/DB — run constantly
pytest -m integration    # Flask routes + temp SQLite + .ics fixtures; APIs mocked
pytest -m smoke          # app starts and key pages/endpoints return 200
pytest                   # everything — must pass before merging into `busybee`
```
- Every test has exactly one of the three markers.
- Never call real Google or Gemini APIs in tests; mock them.
- Add or update tests for any code you change.
- Full details: see TESTING.md.

## LLM
- Primary: Google Gemini API (free tier, key in `.env` as `GEMINI_API_KEY`).
- Fallback: Groq (`GROQ_API_KEY`). Provider chosen by `LLM_PROVIDER` env var.
- All LLM calls go through `app/llm/client.py` — never call a provider SDK
  directly from feature code.
- Never send real user calendar data in tests or demos; use `tests/fixtures/`.

## Git
The team handles all git work. Do not commit, push, merge, rebase or create
branches unless explicitly asked.

## Constraints

### Always
- Stay inside `modules/busybee/`.
- Run `ruff format . && ruff check . && pytest` after changing code, and fix
  failures before saying the work is done.
- Add or update tests for any logic you change.
- Keep the two-page scope (Calendar, Settings) and the feature list above.
- Pick the simplest solution that works; this is a hackathon prototype.
- Ask when a requirement is unclear instead of guessing.

### Ask first
- Adding a new dependency to `requirements.txt`.
- Changing the database schema or the event data fields.
- Changing the scheduling defaults or the rules for free slots, conflicts
  or overload.
- Adding a page, route, feature or external service.
- Changing Google OAuth scopes, `ruff.toml` or `pytest.ini`.
- Deleting or renaming existing files.

### Never
- Commit or print secrets: `.env`, `credentials.json`, `token.json`, API keys.
- Call real Google Calendar, Gemini or Groq APIs from tests.
- Write, move or delete anything in SQLite or Google Calendar without an
  explicit user confirmation in the UI.
- Let the assistant create, move or delete an event without the user's
  explicit confirmation — no auto-confirm, no "confirm all", no executing an
  action straight from the LLM response.
- Let the LLM compute free slots, conflicts or workload — that is Python's job.
- Send real personal calendar data to an LLM in tests or demos; use fixtures.
- Request Google scopes wider than calendar read/write
  (`https://www.googleapis.com/auth/calendar.events`).
- Skip, delete or weaken a test just to make the suite pass.
- Convey meaning with colour alone, or remove keyboard access or labels.
- Present wellbeing/overload messages as medical or mental-health advice —
  keep them short, supportive suggestions (e.g. "Consider adding a break").
- Edit `graide/`, `IOSS/`, `.images/` or anything outside `modules/busybee/`.