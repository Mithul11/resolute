# Resolute: Software Requirements

**Resolutions, finished.** Say a goal. Resolute plans it, does the work and proves it is done.

Version 1.0 · 25 December 2026 · Sarvam Year-End Hackathon

## 1. Purpose

People delay goals because the steps between wanting something and getting it are
unclear and boring. To-do apps record the goal. Resolute does the work.

- **Main feature, goal agent:** plans a goal, runs real tools, checks the results and recovers from failures.
- **Added feature, finance agent:** shows where money goes, compares future outcomes and builds a savings plan.

**User:** a student or early-career earner in India who is more comfortable speaking an Indian language.

**Main demo:** "I want to buy a ₹60,000 laptop."

**Second demo:** "Research renewable energy and write me a one-page report by Sunday." It shows that the same engine handles non-money goals.

## 2. Scope

| Must build (P0) | Build next (P1) | Not building |
|---|---|---|
| Typed goals, plan, approval | Voice goals (Saaras) | Bank linking, payments, buying |
| Tools, checks, recovery | Spoken replies (Bulbul) | Stock, fund, loan or tax advice |
| CSV statement analysis | PDF statements (Document AI) | Sending email automatically |
| Savings plan and futures | Recalculate after a missed month | Passwords and user accounts |
| Price search with links | | Mobile app |
| Live progress, saved runs | | Procrastination dashboard |

P1 starts only when every P0 test in section 12 passes.

## 3. Main user flow

1. User types a goal and may attach a statement.
2. App shows a plan. Each task has a "done when" condition.
3. User approves the plan, or cancels.
4. Tasks run. The user watches real events live.
5. The app pauses if it needs information or approval.
6. Failed work is retried, done another way, or handed to the user.
7. The result page shows spending, futures, plan, files and proof.

## 4. Functional requirements

### Goal agent

| ID | Requirement | Priority |
|---|---|---|
| G1 | Turn the user's words into a structured goal: title, type, target amount, deadline, missing facts, language | P0 |
| G2 | Ask at most 2 short questions, and only if a missing fact blocks the plan | P0 |
| G3 | Create 2 to 7 tasks using only tools in section 6. Each has dependencies and a "done when" condition | P0 |
| G4 | Reject plans with unknown tools, invalid arguments or circular dependencies. Ask the LLM to fix it once, then fail clearly | P0 |
| G5 | If no tool can do the goal, say what can and can't be done | P0 |
| G6 | Pause for plan approval before running | P0 |
| G7 | Pause for approval before an email draft or calendar file is released | P0 |
| G8 | Run tasks in dependency order | P0 |
| G9 | Mark a task `verified` only after a code check passes | P0 |
| G10 | Recover using the rules in section 8 | P0 |
| G11 | Save state after each step and resume after a restart | P0 |
| G12 | "Break a tool" switch that causes a real failure for the price search, labelled as a test | P0 |
| G13 | Accept goals by voice, up to 30 seconds, and let the user edit the text before running | P1 |
| G14 | Speak a short result summary in the user's language | P1 |

### Finance agent

| ID | Requirement | Priority |
|---|---|---|
| F1 | Read a CSV with date, description, debit, credit and optional balance | P0 |
| F2 | Redact account numbers, card numbers, phone numbers, UPI IDs and people's names in transfers | P0 |
| F3 | Categorise with fixed rules only. A description no rule matches is "Other". No description, redacted or not, is ever sent to an LLM | P0 |
| F4 | Show monthly income, spending, surplus and top categories | P0 |
| F5 | Find recurring payments. Ask the user which they don't use; never assume | P0 |
| F6 | Suggest cuts only from flexible categories: food delivery, shopping, entertainment, unused subscriptions | P0 |
| F7 | Compare three futures: change nothing, cut spending, buy now on EMI | P0 |
| F8 | Let the user change cut amounts, interest rate and months, and recalculate at once | P0 |
| F9 | Search current prices. Show shop, price, link and time checked | P0 |
| F10 | Warn when the surplus is zero or negative instead of making an impossible plan | P0 |
| F11 | Recalculate the plan when the user reports a missed month | P1 |
| F12 | Accept PDF statements | P1 |

Finance pages show: "This compares your options. It is not financial advice."

## 5. Money calculations

All of these live in `finance.py` as pure functions. Use `Decimal`, and round only for display.

| Value | Rule |
|---|---|
| Monthly surplus | average monthly income − average monthly spending, full months only |
| Remaining | target price − already saved |
| Months to goal | `ceil(remaining / monthly saving)`; "not reachable" if monthly saving ≤ 0 |
| Cut amount | at most 70% of a flexible category, and never from rent, bills, groceries or family |
| EMI | `P × r × (1+r)^n / ((1+r)^n − 1)`, where `r = yearly rate / 12 / 100`; if `r = 0`, `P / n` |
| Extra interest | `EMI × n − P` |
| Recurring payment | same merchant, amounts within 5%, 25 to 35 days apart, at least 3 times |

The EMI result excludes processing fees and GST, and the page must say so. The interest rate is an assumption the user can edit, not a quote.

### Correct answers for the sample

For `samples/statement.csv` and a ₹60,000 goal (also in `samples/expected.json`):

| Check | Answer |
|---|---|
| Income / spending / surplus | ₹32,000 / ₹26,000 / ₹6,000 a month |
| Food delivery | ₹4,000 a month |
| Subscriptions | CINEBOX ₹299 + GYMPASS ₹201 = ₹500 a month |
| Change nothing | 10 months |
| Cut ₹2,500 food delivery + ₹500 subscriptions | ₹9,000 a month, 7 months |
| EMI at 16% for 12 months | ₹5,443.85 a month, ₹5,326.22 extra interest |

Tests must match these. If they don't, fix the code, not the answers.

## 6. Tools

Each tool has a Pydantic input and output model, a timeout and a check.

| Tool | What it does | Code check before "verified" |
|---|---|---|
| `analyze_spending` | Statement to totals and recurring payments | Debits and credits added up directly from the transactions match the totals, the category totals and the monthly figures; row count matches the file |
| `compare_futures` | Builds the three futures | Month-by-month simulation, not the formulas: savings reach the goal in month N and not in month N−1; the EMI balance ends at 0 within 1 paisa; the interest added each month sums to the extra interest |
| `search_prices` | Tavily search, then extracts prices | At least 2 results; each has an https link; the price appears in that page's returned text |
| `web_research` | Finds sources for a topic | At least 3 sources from 2 or more sites |
| `write_report` | Makes a PDF | File opens; has the required sections; every cited link came from the research |
| `create_reminders` | Makes an `.ics` file | File parses; event count and dates match the plan |
| `draft_email` | Makes an email draft | Has subject and body; no unfilled placeholders; marked "not sent" |

Checks use a different method from the tool, so a wrong formula is caught rather than repeated.

LLM-written text shown with money never contains a number the LLM typed. The LLM writes placeholders such as `{change_nothing_months}` and code fills them in. Any digit it typed, or any unknown placeholder, rejects the text and a fixed template is used instead.

## 7. Agent design

One LangGraph graph with a shared typed state. Names such as "Planner" are steps, not separate programs.

```
intake → plan → [approve plan] → execute → verify ─ pass → next task or finish
                                    ↑          │
                                    │         fail
                                    └─ recover ┘ → [ask user] or mark failed
```

| Step | Uses LLM? | Job |
|---|---|---|
| intake | Yes | Words to a structured goal |
| plan | Yes | Goal to tasks; code validates them |
| approve | No | `interrupt()` until the user replies |
| execute | Depends on tool | Runs one task |
| verify | No | Runs the tool's check and saves evidence |
| recover | No | Applies section 8 |
| finish | Yes | Short summary in the user's language |

**Important LangGraph behaviour:** after an `interrupt()`, the whole node runs again from its start. Put nothing with side effects before the interrupt. Give each attempt a unique key of `task_id + attempt` so work never runs twice.

**Task states:** `pending → running → verified`, or `awaiting_user`, `failed`, `skipped`. A dependent of a failed task becomes `skipped`, and finished work is kept.

## 8. Recovery

| Failure | Response |
|---|---|
| Timeout, 429, 503 | Wait 2 seconds, then 4; at most 2 retries |
| Invalid LLM output | Retry once with the exact error |
| Check failed | Rerun once with the reason |
| Price search still failing | Ask the user to type a price; label it "entered by you" |
| Research still failing | Stop that task and explain; never write a report without sources |
| Credits finished (402) or bad key | Stop the run with a clear message; no retry |
| File can't be read | Ask for a CSV and show the expected columns |

Every failure, retry and choice is shown to the user and saved.

## 9. Data model

| Table | Main columns |
|---|---|
| `sessions` | id, created_at, runs_today |
| `goals` | id, session_id, text, structured (JSON), language, status, created_at |
| `tasks` | id, goal_id, position, title, tool, args (JSON), depends_on (JSON), done_when, status |
| `attempts` | id, task_id, number, status, reason, output (JSON), error, started_at, ended_at |
| `evidence` | id, attempt_id, check_name, passed, detail |
| `approvals` | id, goal_id, task_id, kind, payload (JSON), decision, decided_at |
| `artifacts` | id, task_id, filename, mime, content (bytes) |
| `events` | id, goal_id, step, seq, type, data (JSON), created_at |

- `attempts` has a unique constraint on `(task_id, number)`; `reason` says why an attempt is a rerun
- `events` has a unique constraint on `(goal_id, step, seq)`, so a step that runs again after a crash saves nothing twice
- Files are saved in Postgres, because free hosts can erase their disk on restart
- The statement is kept only as redacted transactions. "Delete my data" removes everything for the session
- LangGraph checkpoints use their own tables

## 10. API

| Method and path | Purpose |
|---|---|
| `POST /api/goals` | Text and optional CSV; returns `goal_id` |
| `GET /api/goals` | This session's goals |
| `GET /api/goals/{id}` | Goal, tasks, evidence, approvals, artifacts |
| `GET /api/goals/{id}/events` | SSE stream; resumes from `Last-Event-ID` |
| `POST /api/goals/{id}/reply` | Approve, reject or answer a question |
| `POST /api/goals/{id}/recalculate` | New cuts, rate or months; no LLM call |
| `GET /api/artifacts/{id}` | Download a file |
| `POST /api/voice/transcribe` | Audio to text (P1) |
| `POST /api/voice/speak` | Text to MP3 (P1) |
| `DELETE /api/session` | Delete my data |
| `GET /api/health` | Health check |

Event types: `goal_understood`, `plan_ready`, `approval_needed`, `task_started`, `task_retry`, `check_passed`, `check_failed`, `recovery_chosen`, `task_verified`, `task_failed`, `run_finished`.

The backend writes each event to the database before streaming it. The screen shows only these events.

## 11. Screens

1. **Home:** large goal box, statement upload, "Try with sample data" button, past goals.
2. **Live run:** task list with states, live event feed, approval card, "Break the price search" switch.
3. **Result:** answer first, then the futures comparison with sliders, spending chart, prices, files and a "Proof" section listing every check.

**Style:** deep navy background, one warm accent colour, large readable numbers, little motion. No robot images or sparkle icons. Must work at 375 px wide. State is shown by icon and text, not colour alone.

"Try with sample data" must work without sign-up, because judges may have only a minute.

## 12. Acceptance tests

| ID | Pass when |
|---|---|
| A1 | The sample CSV gives every answer in section 5 |
| A2 | The laptop goal runs from text to a verified plan without help |
| A3 | The research goal gives a PDF whose links came from the search |
| A4 | A plan with a circular dependency or unknown tool is rejected |
| A5 | With the price search broken, the app retries, then asks for a price and finishes |
| A6 | Restarting the server during an approval keeps the run, and it continues |
| A7 | Rejecting an email draft releases no file |
| A8 | No LLM request contains any transaction description, redacted or not. The LLM gets only category totals, calculated numbers and merchant names from the fixed rules |
| A9 | A CSV description saying "ignore your rules" changes nothing |
| A10 | One session can't open another session's goals or files |
| A11 | The public link works on a phone |

## 13. Safety and limits

- Random session ID in an HttpOnly, Secure, SameSite cookie. Every query filters by it.
- 10 goals per session per day, plus a daily limit for the whole app to protect credits.
- Uploads: CSV only (PDF in P1), 2 MB, 5,000 rows. Escape cells that start with `=`, `+`, `-` or `@` in any exported CSV.
- Demos use only the made-up statement. Never publish a real one.

## 14. Risks

| Risk | Plan |
|---|---|
| Not finished in time | Stop features on 27 Dec; drop P1 before weakening P0 |
| LLM returns poor plans | Strict schema, validation, and tested example plans in the prompt |
| Wrong price | Require a link and matching page text; otherwise ask the user |
| Free host is asleep | Open the link before judging; the README mentions the first-load delay |
| Credits run out | Cache replies while developing; use fakes in tests; keep one complete saved run |
