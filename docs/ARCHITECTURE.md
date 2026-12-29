# Architecture and project structure

## Where the code lives

- `resolute/` is the project (the git repository). It holds the docs, the sample
  data, the `backend/` folder and the `frontend/` folder.
- `backend/app/` is the Python package: the app's code. Python finds code by
  package name, so `python -m app.cli` means "run `cli.py` inside the `app` package".

## Folder tree

```
resolute/                      the project (git repository)
├── .env                       your keys and DATABASE_URL (never committed)
├── .env.example               the list of settings .env needs, with placeholder values
├── .gitignore                 files git must never track
├── .vscode/settings.json      hides cache folders in VS Code's file list
├── README.md                  what Resolute is and how to run it
├── CONTRIBUTING.md            how to set up, test and send a change
├── Dockerfile                 one image: the built frontend, served by the backend
├── docs/
│   ├── ARCHITECTURE.md        this file
│   ├── DETAILS.md             real runs, checks, what is sent to Sarvam, known limits
│   ├── API.md                 the web API, for the frontend
│   ├── FESTIVALS.md           festival dates and the official lists they come from
│   └── SRS.md                 what the app must do, and how each part is checked
├── samples/
│   ├── statement.csv          a sample bank statement to try the app with
│   └── expected.json          the numbers the app must get for that statement
├── frontend/                  the web app (React, Vite, TypeScript, Tailwind)
│   └── src/
│       ├── App.tsx            which screen is open, and what is shared between them
│       ├── screens/           Home, Plan and Money
│       ├── components/        the cards, panels and progress stages they use
│       ├── api.ts, money.ts   the only places that call the backend
│       ├── saved.ts           keeps your plan in this browser
│       ├── tokens.css         every colour in the app
│       └── samples/           recorded real replies for "Try with sample data"
└── backend/                   everything Python
    ├── pyproject.toml         the Python project: name, version, libraries
    ├── uv.lock                exact library versions, so every install is the same
    ├── app/                   the app's code (the Python package)
    │   ├── __init__.py        marks the folder as a package; one-line description
    │   ├── cli.py             the command you run; asks your questions, prints the result
    │   ├── config.py          reads settings and keys from the environment or .env
    │   ├── persistence.py     opens the database, or memory when there is no DATABASE_URL
    │   ├── db.py              the database tables and the small store that writes to them
    │   ├── runner.py          starts, pauses, resumes and finishes one goal
    │   ├── graph.py           the agent's steps: understand, plan, approve, run, finish
    │   ├── execution.py       running each task: run, check, retry, ask you, release files
    │   ├── planner.py         gets a plan: asks the model, retries once, or uses code's fixed plan
    │   ├── planning.py        checks a plan is valid (task count, order, tools, amounts)
    │   ├── prompts.py         the instructions sent to the model, and fixed messages
    │   ├── agent_models.py    the shapes the model's replies must have
    │   ├── sarvam.py          talks to the Sarvam language model, with retries
    │   ├── amounts.py         reads money amounts from your own words
    │   ├── statement.py       reads the bank statement CSV, removing personal data as it reads
    │   ├── statement_format.py finds the table and its columns in different banks' CSV files
    │   ├── redact.py          removes UPI IDs and card, account and phone numbers; names too in statements
    │   ├── categories.py      sorts each payment into a spending category by keyword rules
    │   ├── tools.py           the four tools a plan may use, and their error types
    │   ├── finance.py         all money maths: spending summary and the three futures
    │   ├── search.py          price search with Tavily; code decides which prices are kept
    │   ├── reminders.py       writes the savings-plan calendar file (.ics)
    │   ├── verify.py          the checks that decide whether a task is "verified"
    │   ├── narrate.py         the summary text: the model words it, code fills every number
    │   ├── summary.py         gets the summary: asks the model, retries once, or uses the template
    │   ├── localize.py        Hindi and Tamil summaries from approved sentences; language codes
    │   ├── saaras.py          voice goal: checks the recording's length, then speech to text
    │   ├── mayura.py          translates the summary with placeholders, checks it, fills numbers
    │   ├── bulbul.py          reads the summary aloud as an MP3
    │   ├── api.py             web API: runs, live events, replies, files, saved run
    │   ├── views.py           what the API shows of a run (never a transaction)
    │   ├── limits.py          daily limits per visitor, per network and for the whole app
    │   ├── buddy_api.py       web API for features, speak your mind, sort, task plan, check-in, task sheet
    │   ├── features.py        which features are on; anything not built yet is off
    │   ├── mind.py            speak your mind: Dictate or typed text becomes a checked list
    │   ├── sort.py            Prism sorts each item; code accepts it at 0.80 or more
    │   ├── duedate.py         reads a due date from your words
    │   ├── taskplan.py        3 to 5 checked steps, rescue, template and calendar file
    │   ├── checkin.py         done gives the next step; stuck gives a checked step of 5 minutes or less
    │   ├── research.py        Managed Agent looks a step up; code checks each link and number
    │   ├── tasksheet.py       Document AI reads a task sheet; code reads the printed date
    │   ├── festivals.py       festival alert: dates from official lists, compared with your usual month
    │   ├── nudge.py           a category 30% or more above your usual month: the fact and one option
    │   ├── alerts_api.py      web API for festivals and nudges (code only)
    │   └── server.py          starts the web API
    ├── scripts/               small programs you run by hand (see below)
    ├── tests/                 automated tests; fakes live only here
    │   ├── conftest.py        shared test setup; stops tests using your real database
    │   ├── test_*.py          one file per area, mostly named after the module it tests
    │   └── fixtures/          saved real replies from Tavily and Sarvam, with no keys
    └── output/                calendar files you approved (created when needed; not in git)
```

Folders you can ignore (VS Code hides them): `.venv` (installed libraries),
`.pytest_cache`, `.ruff_cache` and `__pycache__` (caches tools rebuild on their own).

## What happens when you run a goal

From typing the command to seeing the result:

1. **You run** `uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv ...`
   → `cli.py` reads your arguments.
2. **Settings** are loaded from `.env` → `config.py`.
3. **The database opens** (or memory, if there is no `DATABASE_URL`) → `persistence.py`, `db.py`.
4. **Unfinished runs from last time** are resumed first → `runner.py`.
5. **The statement is read** and personal data removed as each line is read →
   `statement.py`, `redact.py`, `categories.py`.
6. **The goal is understood**: the model returns a structured goal; code reads the
   price from your own words → `graph.py` (intake), `sarvam.py`, `prompts.py`,
   `agent_models.py`, `amounts.py`.
7. **A plan is made and checked**: the model proposes, code validates, retries once,
   or uses a fixed plan → `planner.py`, `planning.py`, `tools.py`.
8. **You approve the plan** (the run pauses and waits) → `graph.py` (approve), `cli.py`.
9. **Each task runs**, one at a time, with retries on timeouts → `execution.py`,
   `tools.py`, then the tool's own file:
   - spending and the three futures → `finance.py`
   - prices → `search.py` (Tavily finds pages, the model points, code checks)
   - saving reminders → `reminders.py`
10. **Each task is checked** by code; only a passing check makes it "verified" →
    `execution.py`, `verify.py`.
11. **If something fails**: a failed check is rerun once; a failed price search asks
    you for a price; the calendar file waits for your yes → `execution.py`.
12. **The result is written**: the model words the summary (one retry with code's
    reason, then a fixed template), code fills every number; prices and reminders are
    written by code → `graph.py` (finish), `summary.py`, `narrate.py`, `execution.py`.
13. **You see the result**, and any calendar file you approved is saved to
    `backend/output/` → `cli.py`.

Every step's events are saved to the database before they are shown, so a stopped
run can carry on next time.

## Scripts in `backend/scripts/`

Run each from the `backend/` folder with `uv run python scripts/<name>.py`.

| Script | What it does | When to run it | Costs |
|---|---|---|---|
| `check_expected.py` | Runs the money maths on `samples/statement.csv` and prints expected vs actual for every number in `samples/expected.json`. Exits with an error if any differ. | After any change to the maths, and before each commit. | Free, offline |
| `smoke.py` | Makes one real call to Sarvam and one to Tavily to prove your keys work. Prints the replies, never the keys. | After setting up or changing keys in `.env`. | 1 Sarvam call, 1 Tavily credit |
| `save_tavily_fixture.py` | Runs one real Tavily search for "laptop under 60000 price in India" and saves the reply as `tests/fixtures/tavily_laptop.json` (page text cut to 40,000 characters each). Refuses to save if your key is in the reply. | Only if you want to refresh that test fixture. Tests then need updating. | 1 Tavily credit |
| `live_price_check.py` | Runs the real app once with the arguments you give, answers its questions itself (plan yes, calendar no, price Enter), and saves the real Tavily reply and the model's price pointers as `tests/fixtures/tavily_live.json` and `sarvam_live_pointers.json`. | When you want to test price search against live data. Overwrites those fixtures, so tests may then need updating. | Tavily and several Sarvam calls |
| `summary_live.py` | Runs only the summary step live N times (default 10) on the sample's numbers, and counts how many passed first time, passed on retry or used the template. Prints each rejected text and why. | After changing the summary prompt or its checks. | 1–2 Sarvam calls per run |
| `languages_live.py` | For each of the 10 Indian languages: Bulbul speaks a goal, Saaras hears it, the goal is understood, the summary is made (fixed sentences for Hindi and Tamil, Mayura for the rest) and read aloud. `--out DIR` saves the MP3s. | After changing languages, translation or voice. | About 5 Sarvam calls per language |
| `api_live_run.py` | Drives a running server over HTTP, prints the live events, approves the plan and the calendar file. `--save` writes the saved run used when the daily limit is reached. | To check the API end to end. | One full run |
| `planner_live.py` | Asks the real model for a plan for the laptop goal N times (default 10) and counts how many passed first time, passed on retry or used the fixed plan. | After changing the planner or its prompt. | 1–2 Sarvam calls per run |

## Commands you will use most

```
cd backend
uv run pytest -q                          # all tests (no internet calls, no real database)
uv run python scripts/check_expected.py   # the sample numbers still match
uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS
```
