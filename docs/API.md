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

Feature names: `speak`, `sort`, `task_plan`, `money`, `check_in`, `task_sheet`, `research`, `voice_agent`, `festival`, `nudge`, `explainer`. Hide anything that is `false`. Today only `speak`, `sort`, `task_plan`, `money` and `check_in` can be true.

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
{"task": "project report", "due_words": "Friday", "due_date": null}
```

`due_date` (YYYY-MM-DD) is the date the user confirmed, and it wins over `due_words`.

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
- **Step `type`:** `you_do_it`, `research` (later: "Do this for me") or `reminder`.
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
| `GET /api/saved-run` | A saved real run, marked `"saved": true`, shown when today's limit is reached |
