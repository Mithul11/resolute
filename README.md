<div align="center">

# Resolute

**A buddy that beats procrastination.**

Say what's on your mind. Get a plan whose first step takes 10 minutes or less.

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-20232A?logo=react)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)
![Built with Sarvam](https://img.shields.io/badge/Built%20with-Sarvam%20AI-EF7A3A)

[**Try it live**](https://resolute-buddy.onrender.com) | [Features](#features) | [How it works](#how-it-works) | [Quick start](#quick-start) | [Testing](#testing) | [Docs](#documentation) | [Contributing](#contributing)

</div>

![The Resolute home screen: a microphone, a box for typing, and a recorded example of a note becoming a plan](docs/images/home.png)

> **Try it live: https://resolute-buddy.onrender.com**, with no sign-up. The free server sleeps when nobody is using it, so the first visit can take about a minute.
>
> Built for the Sarvam Year-End Hackathon, December 2026, in the **Stop Procrastinating** track.

## The problem

People put things off because the first step is too big, unclear or boring. A to-do app records the task and then goes quiet. A chatbot will write a plan, but it won't check that the plan fits your time, and it can invent numbers.

Resolute makes the first step small, checks every plan with code, and offers a smaller step when you're stuck.

## Features

| You | Resolute | Sarvam product |
|---|---|---|
| Say or type everything on your mind | makes a list you confirm | Dictate, Sarvam-105B |
| Confirm the list | sorts it into tasks, money goals and thoughts | Prism |
| Add an assignment sheet | reads the title, due date and required items | Document AI |
| Pick a task | makes 3 to 5 steps, the first one 10 minutes or less | Sarvam-105B, with Token Factory as the rescue |
| Reach a "look it up" step | searches the web and brings back short notes with links | Managed Agents |
| Tap "I'm stuck" and say why | gives one step of 5 minutes or less | Saaras, Sarvam-105B |
| Add your bank's CSV | reads common bank layouts, and adds up your month in code | none: the file is read by our own code |
| Pick a money goal | compares three futures, and finds prices with their sources | Sarvam-105B |
| Tap "Listen" | reads the result aloud | Bulbul, with Mayura for translation |

You can speak a goal in English or 10 Indian languages: Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil and Telugu.

<table>
<tr>
<td width="50%"><img src="docs/images/plan.png" alt="A plan with its current step, a smaller step of 5 minutes, and an offer to look the step up"></td>
<td width="50%"><img src="docs/images/money.png" alt="Three ways to pay for a 60,000 rupee laptop: change nothing, spend less, or buy now on EMI"></td>
</tr>
<tr>
<td><b>Plan:</b> one step at a time, and a smaller one when you're stuck</td>
<td><b>Money:</b> three futures for a goal, from the sample statement</td>
</tr>
</table>

## How it works

The models read, sort and write. Code does the maths and decides what is correct.

```mermaid
flowchart LR
    U["You: voice, text or a task sheet"] --> W["Web app (React)"]
    W --> A["API (FastAPI)"]
    A --> S["Sarvam models and agent"]
    A --> T["Tavily price search"]
    S --> C{"Code checks the reply"}
    T --> C
    C -->|passes| R["Shown to you"]
    C -->|fails| F["Retry once, then a rescue or a fixed fallback"]
    F --> R
    A --> D[("Postgres or memory")]
```

| Design rule | What it means here |
|---|---|
| Code does all the maths | Totals, futures and EMIs are worked out in Python with exact decimals. The summary is written with placeholders that code fills in. |
| Code decides "done" | A money task is "verified" only when a separate check passes. A model saying so counts for nothing. |
| Nothing is taken on trust | A looked-up note is dropped unless its link came from the search and its numbers are in that page's text. |
| Nothing runs without a yes | You approve a plan before it starts. Resolute never sends email, pays or buys. |
| Loops are bounded | At most 2 retries for each task and 25 steps for each run. |

## Quick start

You need Git, Python 3.12 or later, [uv](https://docs.astral.sh/uv/), Node.js 22, a [Sarvam API key](https://indus.sarvam.ai/key-management) and a [Tavily API key](https://app.tavily.com).

1. Get the code and make your settings file:

   ```bash
   git clone https://github.com/Mithul11/resolute.git
   cd resolute
   cp .env.example .env
   ```

2. In `.env`, fill in `SARVAM_API_KEY` and `TAVILY_API_KEY`. Change the database line to `DATABASE_URL=` (empty) to keep runs in memory.

3. Build the web app:

   ```bash
   cd frontend
   npm ci
   npm run build
   ```

4. Start the server:

   ```bash
   cd ../backend
   uv sync
   uv run python -m app.server
   ```

5. Open http://localhost:8000. "Try with sample data" shows a recorded run without using your Sarvam credits.

<details>
<summary>Use it from the command line instead</summary>

From `backend/`, run the sample money goal. This calls Sarvam and Tavily:

```bash
uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv --cut "Food delivery=2500" --unused CINEBOX,GYMPASS
```

Add `--break-search` to make the price search fail on purpose and watch the run recover.

</details>

## Deployment

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Mithul11/resolute)

The button reads [`render.yaml`](render.yaml) and asks for your Sarvam and Tavily keys. It sets up no database, so saved money plans are lost when the server restarts, unless you add `DATABASE_URL`.

The [`Dockerfile`](Dockerfile) builds the frontend, and FastAPI serves it with the API on one address. The host sets these variables; nothing secret goes into the image:

| Variable | |
|---|---|
| `SARVAM_API_KEY`, `TAVILY_API_KEY` | needed to start |
| `DATABASE_URL` | Postgres, so runs survive a restart. Use a direct connection, not a pooled one |
| `SESSION_SECRET` | a long random text, used to hash network addresses for the daily limits |
| `TRUST_PROXY` | `true` behind Render, so the limits count visitors and not the proxy |
| `ORIGIN_SECRET` | a long random text. Optional: needed only if another host, such as Vercel, passes requests on and sends it in an `x-origin-secret` header. [`frontend/vercel.json`](frontend/vercel.json) doesn't send it yet, so everyone who comes through Vercel counts as one network |

## Testing

From `backend/`:

```bash
uv run pytest -q                          # no internet calls, no real database
uv run python scripts/check_expected.py   # the sample money numbers still match
```

On 29 December 2026, 872 tests passed and 2 were skipped. The skipped tests need a Postgres database in `TEST_DATABASE_URL`. The task and money journeys were also run in a real browser on the live site, at phone, tablet and desktop sizes. A recorded voice clip, a task sheet, a web look-up, a CSV upload and the Listen button were checked there too.

## Privacy

- We remove UPI IDs and card, account and phone numbers from your notes. Names you type or say are sent to Sarvam, and voice clips are sent as recorded.
- Task sheets are sent to Sarvam as uploaded.
- Your bank statement file is never stored. Its transactions are saved with the run, with personal details removed. No transaction description, date or row is sent to a model.
- API keys stay on the server.

The full list of what is sent is in [Resolute in detail](docs/DETAILS.md#why-it-can-be-trusted).

## Known limits

- The live site has no database, so saved money plans are lost when the server restarts. It also has daily limits, to protect the API credits.
- It has been tested at phone size in a browser, but not on a real phone.
- If the price search fails, Resolute asks you for a price or carries on without one.
- For looked-up notes, code checks links and numbers, not the meaning of a sentence. Open the page before you rely on it.
- Bank statements must be CSV and cover a whole month. The layouts of HDFC, SBI, ICICI and Kotak were tested with made-up files, not real exports.
- Many prices come from articles, not shops, and are labelled that way.
- The EMI rate is an assumption you can change. The comparison is not financial advice.
- Festival alerts and spending nudges work in the API but aren't on screen yet.

## Documentation

| Document | What's in it |
|---|---|
| [Resolute in detail](docs/DETAILS.md) | real runs, how each feature is checked, what is sent to Sarvam, languages |
| [Architecture](docs/ARCHITECTURE.md) | every file, what happens in a run, and the scripts |
| [Web API](docs/API.md) | endpoints, with example requests and replies |
| [Requirements](docs/SRS.md) | what the app was designed to do |
| [Festival dates](docs/FESTIVALS.md) | the dates used, and their official sources |

## Contributing

Bug reports and small, tested changes are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the project's rules and how to send a change.

## License

[MIT](LICENSE)
