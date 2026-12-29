# Resolute

**A buddy that beats procrastination.** Say what's on your mind. Resolute turns it into a list, then a plan whose first step takes 10 minutes or less, and stays with you while you do it. If the thing you're putting off costs money, it works out when you can afford it.

> **Status:** Resolute runs today as a web app with three screens (Home, Plan and Money), and from the command line. It isn't hosted yet: the live link and demo video are coming soon.

## The problem

People put things off because the first step is too big, unclear or boring. A to-do app records the task and then goes quiet. A chatbot will write a plan, but it won't check that the plan fits your time, and it can invent numbers.

Resolute makes the first step small, checks every plan with code, and gives you a smaller step when you're stuck.

## What it does

| You | Resolute | Sarvam product |
|---|---|---|
| Say or type everything on your mind | makes a list you confirm | Dictate, Sarvam-105B |
| | sorts it into tasks, money goals and thoughts | Prism |
| Add an assignment sheet | reads the title, due date and required items | Document AI |
| Pick a task | makes 3 to 5 steps, the first one 10 minutes or less | Sarvam-105B, with Token Factory as the rescue |
| Reach a "look it up" step | searches the web and brings back short notes with links | Managed Agents |
| Tap "I'm stuck", and type or say why | gives one step of 5 minutes or less | Sarvam-105B, Saaras |
| Pick a money goal | compares three futures and finds prices | Sarvam-105B |
| Tap "Listen" | reads the result aloud | Bulbul, with Mayura for translation |

## A real money run

```
uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS
```

Every number below was produced by our code from [`samples/statement.csv`](samples/statement.csv), a sample statement with no real person's data. No number was written by a language model.

**From the statement:** you earn ₹32,000 a month and spend ₹26,000, which leaves ₹6,000. Your biggest monthly expenses are Rent (₹10,000), Groceries (₹4,200) and Food delivery (₹4,000). Code also found two subscriptions you said you don't use: CINEBOX and GYMPASS (₹500 a month together).

**Three futures for the ₹60,000 laptop:**

| Future | Per month | Result |
|---|---|---|
| Change nothing | save ₹6,000 | goal reached in 10 months |
| Cut spending (Food delivery ₹2,500 + the two subscriptions ₹500 = ₹3,000) | save ₹9,000 | goal reached in 7 months |
| Buy now on EMI (16% a year, 12 months; the rate is an assumption you can change) | pay ₹5,443.85 | ₹65,326.22 in all, ₹5,326.22 of extra interest; fits within the ₹6,000 surplus |

**Cost of waiting** (the cut-spending plan, run on 25 Dec 2026, so saving starts 1 Jan 2027; assumes nothing is saved while you wait):

| Start | Goal reached | Avoidable spending while waiting |
|---|---|---|
| Now | July 2027 | none |
| In 1 month | August 2027 | ₹3,000 |
| In 3 months | October 2027 | ₹9,000 |
| In 6 months | January 2028 | ₹18,000 |

The same run also searched the web for current laptop prices from ₹30,000 to ₹72,000 (half the budget to 20% over it). Each price is labelled within or over budget and linked to the page it came from. Many prices come from articles, such as "best laptops under ₹60,000" lists, rather than shop pages. Code labels each of those "price listed in an article, confirm with the shop" and never calls them live prices. In this run all 8 prices shown came from articles. It then made a calendar file of 7 monthly ₹9,000 saving reminders, which is saved only after you say yes.

## Host it

The [`Dockerfile`](Dockerfile) builds the frontend, and FastAPI serves it with the API on one address. The host sets these variables; nothing secret goes into the image:

| Variable | |
|---|---|
| `SARVAM_API_KEY`, `TAVILY_API_KEY` | needed to start |
| `DATABASE_URL` | Postgres, so runs survive a restart. Use a direct connection, not a pooled one |
| `SESSION_SECRET` | a long random text, used to hash network addresses for the daily limits |
| `TRUST_PROXY` | `true` behind Render, so the limits count visitors and not the proxy |
| `ORIGIN_SECRET` | a long random text, with the same value on Vercel, which adds it to every API request. Without it, everyone who comes through Vercel counts as one network |

## Break a tool

Add `--break-search` and the price search is sent to an address that can't be reached, so you can watch the run recover:

```
uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS --break-search
```

Real output from that run on 25 Dec 2026, shortened (every line is copied as printed):

```
[task_started] {"task": "t2", "tool": "search_prices", "attempt": 1}
[task_retry] {"task": "t2", "attempt": 1, "retry": 1, "wait_seconds": 2.0, "reason": "Couldn't reach the price search (ConnectError)."}
[task_retry] {"task": "t2", "attempt": 1, "retry": 2, "wait_seconds": 4.0, "reason": "Couldn't reach the price search (ConnectError)."}
[task_failed] {"task": "t2", "error": "Couldn't reach the price search (ConnectError). Still failing after 2 retries."}
[recovery_chosen] {"task": "t2", "choice": "ask you for a price", "reason": "Couldn't reach the price search (ConnectError). Still failing after 2 retries."}

The price search failed: Couldn't reach the price search (ConnectError). Still failing after 2 retries.
The live price search failed. Type a price you found, or press Enter to continue without live prices.
Price (or Enter to continue without): [continued_without_prices] {"task": "t2", "label": "no live prices: you chose to continue without them", "note": "you pressed Enter"}
...
Status: done
...
TEST: price search broken on purpose.
Prices: no live prices: you chose to continue without them (you pressed Enter). The search failed: Couldn't reach the price search (ConnectError). Still failing after 2 retries.

t1 analyze_spending: verified (attempt 1)
t2 search_prices: no_live_prices (attempt 1)
t3 compare_futures: verified (attempt 1)
t4 create_reminders: verified (attempt 1)
```

The search is retried twice (after 2 s, then 4 s), then you are asked for a price. The run never pretends: the result says plainly that there are no live prices, and the other tasks are still verified.

## Get it done: speak your mind, sort, plan, check in and task sheets

All of this is on the Home and Plan screens, and in the web API (`docs/API.md`):

1. **Speak your mind** (`POST /api/mind`).
   - One recording (WAV or M4A, at most 28 seconds, measured by code first) or a typed note becomes a list of items for you to confirm or edit. Sarvam **Dictate** turns speech into the list; a typed note is split by Sarvam-105B.
   - Code keeps a due phrase only if those exact words were said. If the list can't be split, the whole note becomes one item to edit.
2. **Sort** (`POST /api/sort`).
   - Sarvam **Prism** says how likely each item is to be a task, a money goal or just a thought. Code picks the most likely kind itself and accepts it only at 0.80 or more; below that, you choose.
   - The whole sentence is sent as context: in a live test, "project report" alone scored 0.76, and with the sentence 0.97.
3. **Task plan** (`POST /api/plan`).
   - Sarvam-105B proposes 3 to 5 steps. Code checks them: the first takes 10 minutes or less, none takes over 60, and all fit before the due date.
   - A rejected plan goes back once with code's reason. After two rejections, Token Factory (`deepseekv4.1-flash-1214`, thinking off) gets one try, then fixed steps are used.
   - Code reads the due date from your words ("Friday", "in 3 days", "1 January 2027", Hindi and Tamil day words), and you confirm it. Code places the steps on days and can save them as a calendar file.

4. **Check-in** (`POST /api/checkin`).
   - **Done** moves you to the next step. That is code only, with no model call.
   - **Stuck** gives one smaller step. You can say why (typed, or spoken and written down by **Saaras** for you to confirm). Sarvam-105B suggests the step, and code checks it: 5 minutes or less, shorter than the step you're stuck on, and no blaming words. A rejected step goes back once; after that, a fixed, kind step is used.

5. **Task sheet** (`POST /api/tasksheet`).
   - Upload an assignment sheet (PDF, JPEG or PNG; at most 5 MB and 10 pages). Sarvam **Document AI** fills three fields: the title, the due date exactly as printed, and the items the work must include. A value it can't find stays empty.
   - Code reads the printed date (including day-first dates such as 01/01/2027) and checks that any printed weekday matches it. You confirm the title and the date, then make a plan from it. The required items go to Sarvam-105B with the task, so the steps can cover them.

6. **Look it up** (`POST /api/research`).
   - When a step is "look it up", a Sarvam **Managed Agent** can do it. It has web search and nothing else, makes at most 2 searches, and gets only the task and the step.
   - Code checks each note before you see it. Its link must be a page the search returned, and every number in it must be in that page's search text. A note that fails is dropped.
   - The session is deleted afterwards. One look-up a day for each visitor, and 10 for the whole app.
   - **Tested live on 29 Dec 2026:** for a step about solar power in India, it made 2 searches and returned 4 notes with links in 16 seconds. All 4 passed code's checks.
   - **Known limit:** code checks links and numbers, not the meaning of a sentence. Open the page before you rely on it.

**Tested live on 26 Dec 2026:**
- Spoken: "My project report is due Friday, and I also want a 60000 rupee laptop."
- Dictate gave two items: "project report" (due "Friday") and "60000 rupee laptop".
- Prism sorted them as a task (0.97) and a money goal (0.97).
- **Plan:** code rejected the model's first plan, because its first step took 15 minutes. The retry passed with 4 steps (65 minutes, all today), and "Friday" was read as 1 January 2027.
- **Check-in:** stuck on "Write the introduction" (25 minutes) because of a blank page, Sarvam-105B suggested "Write down three key points you already know about the project, then use them to draft one sentence for the introduction" (3 minutes). Code's checks passed it first time.
- **Task sheet:** Document AI read a made-up one-page sheet in 2.6 seconds. It found the title "Project report on renewable energy", the due date as printed ("Friday, 1 January 2027") and all three required items (confidence 0.94 to 0.97). Code read the date as 1 January 2027. With the three required items sent too, Sarvam-105B's plan was rejected twice, because its first step took 15 minutes. Token Factory's rescue passed: 5 steps (115 minutes), with one each for the introduction, the five sources, and the summary with conclusion and references.
- **Forced rescue:** a rescue forced for the demo gave 5 steps from Token Factory, all passing code's checks. The result says it was forced. The switch can only be set on the server, never by a request.

**Your notes and privacy:** We remove UPI IDs and card, account and phone numbers from your notes. Names you type or say are sent to Sarvam, and voice clips are sent as recorded. Bank statements keep the stricter redaction described below.

## Festivals and spending nudges

Both are worked out by code alone, with no model. They run through the web API (`docs/API.md`) and are not yet on screen.

- **Festival alert** (`POST /api/festivals/alerts`).
  - You choose which festivals matter to you; none is assumed.
  - For each chosen festival within 30 days, code finds that festival's last date in your statement and compares that month's spending with a usual month. With your goal's monthly saving, it says how much extra you can spend and still keep the goal on track.
  - If the statement has no earlier date for the festival, it asks for your budget instead of guessing.
  - Every date (New Year, Makar Sankranti/Pongal, Holi, Eid, Onam, Durga Puja, Diwali and Christmas, for 2026 and 2027) was checked against an official Government of India holiday list. The sources are in [docs/FESTIVALS.md](docs/FESTIVALS.md).
- **Spending nudge** (`POST /api/nudge`). When a category in your latest full month is 30% or more above your own usual month, it states the fact and one option, such as "You spent ₹2,800 on Food delivery in November 2026, 40% more than your usual ₹2,000. One option: set a ₹2,000 limit for Food delivery next month."

**Tested on 26 Dec 2026** against the running app with made-up statements:
- With the sample statement, New Year (6 days away) and Makar Sankranti (19 days away) were flagged. Neither is in the statement, so the app asked for a budget. With a saving of ₹1,500 a month, it said up to ₹4,500 extra keeps the goal on track.
- The sample statement spends the same each month, so it gave no nudge. The test statement gave two: Food delivery (40% above usual) and Transport (30%).

## How we use Sarvam

**Working today:**
- **Sarvam-105B** (`sarvam-105b`, chat completions with strict JSON schemas). It does these jobs:
  1. understands the goal and picks out the words where you state a price;
  2. proposes a plan made of our tools;
  3. points to product names and prices in web page text;
  4. words the final summary;
  5. splits a typed note into items, proposes the steps of a task plan, and offers one smaller step when you're stuck.

  Code checks every reply before it is used.

- **Saaras** (`saaras:v4`, speech to text, language detected automatically): say your goal aloud. Code measures the recording first (at most 28 seconds) and shows you what it heard; nothing starts until you press Enter or type a correction. At a check-in, it writes down why you're stuck, for you to confirm.
- **Mayura** (`mayura:v1`; `sarvam-translate:v1` for longer text, or for one more try when a translation fails the check): translates the summary into Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi and Telugu. It translates the text while every number is still a placeholder. Code then checks that each placeholder is still there exactly once and that no digit was added, and only then fills in the numbers. A failed check shows the English summary and says why.
- **Bulbul** (`bulbul:v3`, speaker `priya`): reads the summary aloud as an MP3 in the goal's language.
- **Dictate** (`POST /v2/dictate` with `output_rules`): turns one recording of what's on your mind into a list of items.
- **Prism** (Decisions API, `sarvam-prism`): gives the probability that each item is a task, a money goal or a thought.
- **Token Factory** (`deepseekv4.1-flash-1214`, `reasoning_effort: "none"`): rescues a task plan after Sarvam-105B's plan is rejected twice.
- **Managed Agents** (`sarvam-managed-agents` 0.2.0): does one "look it up" step with web search only, and answers in a fixed JSON shape that code checks.
- **Document AI** (`/doc-ai/v1/job/extract`, then the job's status and results): reads a task sheet into a fixed schema of title, due date as printed and required items. Bank statements are never sent to it.

## Why it can be trusted

- **Code does all the maths.** Spending totals, the three futures, the EMI and the cost of waiting are calculated in Python with exact decimals. The model never calculates.
- **Code decides when a task is done.** Each task is "verified" only when its check passes. The checks use a different method from the calculation: for example, they simulate the savings and the EMI month by month, and read the calendar file back. A model saying "done" counts for nothing.
- **The model can't put a number on screen.** The summary is written with placeholders such as `{monthly_surplus}` that code fills in. A reply containing any digit, or one that re-ranks your expenses, is rejected. Code sends the exact reason back once; if the second reply is also rejected, a fixed template is used instead. In 10 live tries of the sample summary, 7 passed first time, 3 passed on the retry and none needed the template.
- **The model points, code reads.** For prices, the model only says where a name and price appear in a web page. Code reads the price itself, checks that the name and price are really on that page, and drops anything it can't confirm.
- **Plans are checked.** A plan with unknown tools, a loop or the wrong number of tasks is sent back once. If it fails again, code uses a fixed safe plan. Each task is retried at most twice, and a run is capped at 25 steps.
- **Nothing happens without your yes.** You approve the plan before anything runs, and the calendar file is saved only if you approve it. Resolute never sends email, pays or buys.

**Exactly what is sent to the model:**
1. Your goal, as you typed it.
2. The goal in structured form: title, type, language, item and the words where you stated a price. Also yes/no flags (statement attached, price known) and our list of tools.
3. The item name (for example "laptop") and short pieces of web pages returned by the Tavily price search.
4. For the summary, finished values only: monthly income, spending and surplus; your top three spending categories with their amounts; the names of subscriptions our rules recognised (such as CINEBOX); the goal's price; and the three futures.

5. For notes: to Dictate, your recording as recorded; to Sarvam-105B and Prism, the text of your notes with UPI IDs and card, account and phone numbers removed (names are not removed); for a task plan, the task, any required items from a task sheet, and the time code worked out is available; for a check-in, the task, the step you're stuck on and your reason.
   For a look-up, the Managed Agent gets the task and that one step, with the same numbers removed.
6. To Saaras: your voice recording, only if you speak your goal or why you're stuck. To Document AI: the task sheet you upload, as it is, under the name `sheet.pdf` (or `.jpg`/`.png`), never your own file name. To Mayura: the English summary with every number still a placeholder. To Bulbul: the finished summary, to be read aloud.

**Never sent:** any transaction description, date, balance or row of your statement. Names, UPI IDs and card, account and phone numbers are removed from the statement as it is read, and the raw file is never stored. The price-search query is built by code from the item and your price only.

## Languages

Resolute supports English and the 10 Indian languages that Sarvam's speech and translation models cover: Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil and Telugu.

| | Hindi, Tamil | Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Telugu | English |
|---|---|---|---|
| Speak your goal (Saaras) | ✓ | ✓ | ✓ |
| Price read from your words, by code | ✓ | ✓ | ✓ |
| Summary | Fixed sentences written and approved by a person. No model and no machine translation. Every category name and month word is in Hindi or Tamil | Model writes it in English, Mayura translates it, code checks it. Shown with the label **"Machine translated"** and the English beside it | Model writes it, code checks it |
| Summary read aloud (Bulbul) | ✓ | ✓ | ✓ |

**Tested live on 25 Dec 2026** (`scripts/languages_live.py`): for each of the 10 languages, Bulbul spoke a goal for a ₹60,000 laptop, Saaras heard it, the goal was understood and code read the price as ₹60,000. Saaras detected the right language every time.
- Hindi and Tamil gave exactly the approved sentences.
- All eight machine-translated languages passed the translation check.
- Malayalam needed a fix: `mayura:v1` dropped the EMI tenure from one long sentence in 3 of 3 tries. Now, when a translation fails the check, code tries `sarvam-translate:v1` once with the same check. After the fix, Malayalam passed 3 of 3.
- **Known limits:**
  - In the eight machine-translated languages, category names and "N months" stay in English, because code fills them in after translating.
  - Machine translation can shift the meaning of a sentence. This is why the English is always shown beside it.
- The model sometimes names Odia `or-IN`; code maps it to Sarvam's `od-IN`.

Reading the price is covered by automated tests in all 10 languages, plus romanised forms such as "60 hazar", "1.2 lakh" and "2 karod".

## Setup

You need Git, Python 3.12 or later, [uv](https://docs.astral.sh/uv/), a Sarvam API key and a Tavily API key.

1. Clone the project:
   ```
   git clone https://github.com/Mithul11/resolute.git
   cd resolute
   ```
2. Copy the settings file: `cp .env.example .env`. Then in `.env`, fill in `SARVAM_API_KEY` and `TAVILY_API_KEY`, and change the `DATABASE_URL` line to `DATABASE_URL=` (empty), so that runs are kept in memory.
3. Install:
   ```
   cd backend
   uv sync
   ```
4. Check it works offline (no internet calls, no database):
   ```
   uv run pytest -q
   uv run python scripts/check_expected.py
   ```
   All tests should pass; the 2 Postgres tests are skipped without a database. The script should end with `30 of 30 match.`
5. Run the sample goal (this calls Sarvam and Tavily):
   ```
   uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS
   ```
   Approve the plan with `y`. At the end, answer `y` to save the calendar file to `backend/output/`, or `n` to skip it.

These steps were tested from a fresh clone of this repository.

## Live app and demo video

- **Live link:** coming soon
- **Demo video:** coming soon

## Project structure

### Where the code lives

- `resolute/` is the project (the git repository). It holds the docs, the sample
  data and the `backend/` folder.
- `backend/app/` is the Python package: the app's code. Python finds code by
  package name, so `python -m app.cli` means "run `cli.py` inside the `app` package".

### Folder tree

```
resolute/                      the project (git repository)
├── .env                       your keys and DATABASE_URL (never committed)
├── .env.example               the list of settings .env needs, with placeholder values
├── .gitignore                 files git must never track
├── .vscode/settings.json      hides cache folders in VS Code's file list
├── README.md                  this file
├── docs/
│   ├── API.md                 the web API, for the frontend
│   ├── FESTIVALS.md           festival dates and the official lists they come from
│   └── SRS.md                 what the app must do, and how each part is checked
├── samples/
│   ├── statement.csv          a sample bank statement to try the app with
│   └── expected.json          the numbers the app must get for that statement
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

### What happens when you run a goal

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

### Scripts in `backend/scripts/`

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

### Commands you will use most

```
cd backend
uv run pytest -q                          # all tests (no internet calls, no real database)
uv run python scripts/check_expected.py   # the sample numbers still match
uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS
```
