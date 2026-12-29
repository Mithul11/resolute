# Resolute API

For the frontend. All routes are under `/api`, on the same origin as the app. The visitor is a random id in an HttpOnly cookie (`resolute_visitor`), set on the first counted call; the browser just sends cookies.

Real responses for every route below are in `frontend/src/samples/` (recorded on 26 Dec 2026 with live Sarvam calls). Use them to build screens; the app itself must call the API.

**Errors** always look like `{"error": "a sentence the user can read"}`:

| Status | When |
|---|---|
| 400 | A bad request, with the reason |
| 404 | No such run |
| 409 | The run is busy, or not waiting for an answer |
| 413 | The file is too large |
| 422 | The input can't be used, such as a recording over 28 s. Request-shape errors from FastAPI also use 422, as `{"detail": [...]}` |
| 429 | Today's limit is reached. Money goals also get `"saved_run": "/api/saved-run"` |
| 503 | The feature is off |

## Features

`GET /api/features` → `{"features": {...}, "prism_threshold": 0.8, "notes_privacy": "We remove UPI IDs and card, account and phone numbers from your notes. Names you type or say are sent to Sarvam, and voice clips are sent as recorded."}`

The Home screen shows `notes_privacy` as it is, next to the microphone and the text box.

Feature names: `speak`, `sort`, `task_plan`, `money`, `check_in`, `task_sheet`, `research`, `voice_agent`, `festival`, `nudge`, `explainer`. Hide anything that is `false`. Today `voice_agent` and `explainer` are always false.

## Speak your mind

`POST /api/mind`: a multipart form with exactly one of:
- `audio`: WAV (best: 16 kHz mono, made with the Web Audio API) or M4A. 28 seconds at most and 8 MB at most. Code measures the length before anything is sent. Other formats, such as WebM, are refused.
- `text`: 1 to 1,000 characters.

Response:

```json
{"source": "voice", "heard": "My project report is due Friday, and I also want a 60000 rupee laptop.",
 "language": "en-IN", "seconds": 6.0, "note": null,
 "items": [{"id": "i1", "text": "project report", "due_words": "Friday"},
           {"id": "i2", "text": "60000 rupee laptop", "due_words": null}]}
```

- Show `heard` and the items, and let the user edit, delete or add items before going on. This is the "Please confirm" card.
- `due_words` is kept only if those exact words were said.
- `note` is set when the text couldn't be split, in which case the whole thing is one item.
- For typed text, `heard`, `language` and `seconds` are null.
- Counted against the daily limit ("speak").

## Sort

`POST /api/sort`

Request:

```json
{"items": [{"id": "i1", "text": "project report", "due_words": "Friday"},
           {"id": "i2", "text": "60000 rupee laptop", "due_words": null}],
 "context": "My project report is due Friday, and I also want a 60000 rupee laptop."}
```

At most 10 items. Send `context`: it is the sentence heard or typed. Without it, Prism was much less sure (0.76 against 0.97, tested live).

Response:

```json
{"threshold": 0.8, "note": null,
 "items": [{"id": "i1", "text": "project report", "kind": "task", "suggested": "task",
            "probability": 0.9722, "confidence": 0.9582, "needs_you": false},
           {"id": "i2", "text": "60000 rupee laptop", "kind": "money_goal", "suggested": "money_goal",
            "probability": 0.9703, "confidence": 0.9555, "needs_you": false}]}
```

- `kind` is one of `task`, `money_goal` or `thought`. It is null when `needs_you` is true; then ask the user, offering `suggested` first.
- Code picks the most likely kind and accepts it only at a probability of 0.80 or more. `confidence` is for information only.
- If Prism fails, every item has `needs_you: true` and `note` says why.
- A `money_goal` goes to the money run (`POST /api/goals`, below).

## Task plan

`POST /api/plan`

Request:

```json
{"task": "project report", "due_words": "Friday", "due_date": null, "required_items": []}
```

`due_date` (YYYY-MM-DD) is the date the user confirmed, and it wins over `due_words`. `required_items` is optional: up to 20 strings of 200 characters or less, such as a task sheet's list. They go to the model as data, with phone, UPI, card and account numbers removed, and come back unchanged in the reply. Code does not check that the steps cover them.

Response (the full one is in `samples/plan.json`):

```json
{"task": "project report", "due_date": "2027-01-01", "due_date_source": "read from your words",
 "confirm_due_date": true, "how": "retry", "fits": true, "total_minutes": 65, "forced": false,
 "note": null,
 "steps": [{"n": 1, "text": "Gather the notes and materials you already have for the project report.",
            "minutes": 10, "type": "you_do_it", "day": "2026-12-26"}],
 "rejected": [{"attempt": 1, "reason": "the first step takes 15 minutes; it must take 10 or less",
               "steps": [...]}]}
```

- **`how`:** `model` (passed first time), `retry` (passed after code's reason), `rescue` (Token Factory, after two rejections) or `template` (fixed steps). Show it honestly. When `forced` is true, say the rescue was forced for the demo.
- **`confirm_due_date`:** true means code read the date from the user's words (or found none), so ask the user to confirm or pick one. Then call again with `due_date`.
- **`fits`:** null when there is no due date; false comes with a `note`.
- **Step `type`:** `you_do_it`, `research` (offer "Look it up for me", below) or `reminder`.
- The user approves the plan before anything runs.
- A due date in the past gets 400. Counted against the daily limit ("plan").

`POST /api/plan/calendar` with `{"task", "steps", "due_date"}`, sending the steps exactly as `/api/plan` returned them, gives a `text/calendar` file (`resolute-plan.ics`): one all-day event per step on its day. Code checks the steps again and refuses a plan it didn't make (400).

## Check-in

`POST /api/checkin`

Request (send the plan's steps as `/api/plan` returned them; `current` is the step the check-in is about, counted from 1):

```json
{"task": "Project report", "current": 2, "status": "stuck",
 "reason": "I keep staring at the blank page and don't know how to begin the introduction",
 "steps": [{"text": "Gather the notes...", "minutes": 10},
           {"text": "Write the introduction and outline the main sections.", "minutes": 25},
           {"text": "Draft the findings section.", "minutes": 30}]}
```

- **`status: "done"`** → `{"status": "done", "all_done": false, "next": {"n": 3, "text": "...", "minutes": 30}}`. Pure code: no model call and not counted against any limit. `all_done: true` and `next: null` after the last step.
- **`status: "stuck"`** → one smaller step (full example in `samples/checkin.json`):

```json
{"status": "stuck", "current": 2, "how": "model", "rejected": [],
 "step": {"text": "Write down three key points you already know about the project, then use them to draft one sentence for the introduction.",
          "minutes": 3, "type": "you_do_it"}}
```

- Code checks the smaller step: 1 to 5 minutes, and shorter than the step they are stuck on; not the same step; no blaming words ("lazy", "excuses"...). A rejected step goes back once with code's reason (`how: "retry"`); after that a fixed, kind step is used (`how: "template"`). `reason` is optional (300 characters or less). Counted against the daily limit ("check-ins").
- `current` past the last step gets 400.

`POST /api/checkin/hear` with form field `audio` (WAV or M4A, 28 s or less) → `{"heard": "...", "language": "hi-IN", "confirm": true}`. Saaras writes down why they are stuck. Show it in an editable box; the user confirms it, then send it as `reason`. A failed hearing gets 422 "Try again, or type it." Counted with check-ins. The recording is not kept.

## Look it up

`POST /api/research` with `{"task": "...", "step": "..."}` (200 characters each) does one `research` step with a Sarvam Managed Agent. It takes about 15 seconds.

```json
{"notes": [{"text": "...", "url": "https://...", "site": "ddnews.gov.in", "title": "..."}],
 "dropped": 0, "searches": ["India installed solar power capacity MW 2026 MNRE"]}
```

- Code keeps a note only when its link is a page the search returned and every number in it is in that page's search text. `dropped` counts the rest.
- When the look-up fails, or no note passes, it gets 502 with a message to show.
- It has its own daily limits: 1 per visitor, 3 per network and 10 for the whole app.

## Task sheet

`POST /api/tasksheet`, multipart field `file`: a PDF, JPEG or PNG, at most 5 MB and 10 pages. Code checks the type, size and page count before anything is sent or counted. Sarvam Document AI reads it, which takes a few seconds. The file is not kept, and your file name is never sent.

```json
{"title": "Project report on renewable energy", "due_date_printed": "Friday, 1 January 2027",
 "due_date": "2027-01-01", "required_items": ["Introduction of one page", "Summary of five sources",
 "Conclusion and references"], "confidence": {"title": 0.942, "due_date": 0.9571, "required_items": 0.9668},
 "pages": 1, "status": "completed", "seconds": 2.58, "confirm": true, "notes": []}
```

- A value Document AI can't find is `null` (or `[]` for items). `due_date` is read by code from `due_date_printed`; it is `null` when code can't read a date from today onwards.
- `confirm` is always true: show the title and the date for the user to confirm or edit. Then call `POST /api/plan` with `task` set to the title, `due_date` set to the date they confirmed, and `required_items` as returned, after any edits (`samples/tasksheet.json`).
- `notes`: things to check, such as a printed weekday that doesn't match the date, no title, or only part of the sheet read.
- Errors: 413 over 5 MB; 422 for another file type, over 10 pages, a job that failed, or "We couldn't read the sheet just now. Try again, or type the task." Counted against the daily limit ("task sheets"). Never offer this upload for bank statements.

## Festival alert

Code only: no model call, so there is no daily limit. Dates come from official Government of India holiday lists (`docs/FESTIVALS.md`). Never pre-select a festival: the user chooses.

`GET /api/festivals` → `{"festivals": [{"key", "name", "next_date", "listed_as", "source": {"title", "url"}, "moon_note"}], "window_days": 30, "choose": "..."}`. Keys: `new_year`, `sankranti_pongal`, `holi`, `eid_ul_fitr`, `onam`, `durga_puja`, `diwali`, `christmas`. Show the source with each date, and `moon_note` when set.

`POST /api/festivals/alerts`, multipart form:

| Field | |
|---|---|
| `file` or `use_sample=true` | the statement, as for money goals |
| `festivals` | the user's choice, comma-separated keys (required) |
| `monthly_saving` | optional: the goal's monthly saving, from the money plan |
| `budgets` | optional JSON, such as `{"new_year": 800}`: extra the user plans to spend |

Response: `{"today", "window_days": 30, "alerts": [...]}`, one alert per chosen festival 0 to 30 days away (full example in `samples/festivals.json`):

```json
{"key": "new_year", "name": "New Year", "date": "2027-01-01", "days_away": 6,
 "source": {"title": "DoPT O.M. ...", "url": "https://..."}, "moon_note": null,
 "last_time": null, "usual_month_spend": "26000.00", "usual_months": ["2026-09", "2026-10"],
 "goal_monthly_saving": "1500.00", "room": "4500.00",
 "needs_budget": true, "budget": "800.00", "budget_fits": true, "message": "We can't see an earlier New Year ..."}
```

- **`last_time`:** `{date, month, month_spend, extra}` when the festival's last date falls in a full month of the statement. `extra` is that month's spending minus the usual month. A usual month is the average of full months with none of the chosen festivals.
- **`needs_budget: true`:** there is no earlier date to compare with, so ask the user how much extra they plan to spend, then send it in `budgets`. Code never guesses.
- **`room`:** how much more than a usual month can be spent and still save `goal_monthly_saving` (income − usual spending − saving, never below 0). It is null without `monthly_saving`. `budget_fits` compares the budget with `room`.
- 400 for no festival chosen, an unknown key, a bad amount or bad budgets.

## Spending nudge

`POST /api/nudge`, multipart: `file` or `use_sample=true`, and optional `festivals` (the user's choice). Code only.

```json
{"threshold_percent": 30, "month": "2026-11", "usual_months": ["2026-08", "2026-09", "2026-10"],
 "items": [{"category": "Food delivery", "this_month": "2800.00", "usual": "2000.00", "percent_above": 40,
            "fact": "You spent ₹2,800 on Food delivery in November 2026, 40% more than your usual ₹2,000.",
            "option": "One option: set a ₹2,000 limit for Food delivery next month."}],
 "festival_note": "November 2026 had Diwali, which may explain some of this.", "note": null}
```

The latest full month is compared, category by category, with the average of the earlier full months. A category is shown when it is 30% or more above that average. Show `fact` and `option` as they are: they never scold. A category with no earlier spending is not shown. With fewer than two full months, `items` is empty and `note` says why. The sample statement spends the same each month, so it gives no items.

## Money (built earlier)

| Route | What it does |
|---|---|
| `GET /api/health` | `{"ok": true}` |
| `GET /api/sample` | The sample statement's preview: income, spend, surplus, the cuts allowed and the subscriptions found |
| `POST /api/statements` | The same preview for an uploaded CSV (`file`, 2 MB and 5,000 rows at most; never stored) |
| `POST /api/goals` | Starts a money run. Form: `goal`, `file` or `use_sample=true`, `cuts` (JSON), `unused`, `break_search`. Returns 201 `{"id"}` |
| `GET /api/goals/{id}` | The run as it stands (`samples/money.json` shows a finished one) |
| `GET /api/goals/{id}/events` | Live events (Server-Sent Events), replayed from `Last-Event-ID` |
| `POST /api/goals/{id}/reply` | `{"approve": true or false}` for a plan or file question, or `{"price": "..."}` when asked |
| `GET /api/goals/{id}/files/{name}` | An approved file, such as the calendar reminders |
| `GET /api/goals/{id}/listen` | The finished run's summary read aloud (Bulbul, MP3). Takes only the run id; the audio is saved per run and language, so replays cost nothing. 409 before the run is done, 503 if it can't be read just now |
| `GET /api/saved-run` | A saved real run, marked `"saved": true`, shown when today's limit is reached |
