# Resolute: Build Plan for Claude Code

Build ends 29 Dec at 8 PM IST. Leaderboard updates close at 12 AM IST on 30 Dec.

## Before you start

- [ ] Luma registration confirmed
- [ ] Sarvam API key: https://indus.sarvam.ai/key-management
- [ ] Tavily key (free plan): https://app.tavily.com
- [ ] Neon Postgres database (free plan): https://console.neon.tech
- [ ] Public GitHub repo containing this folder
- [ ] `.env` made from `.env.example`

Optional, gives Claude Code the live Sarvam docs:

```
claude mcp add --transport http sarvam-docs https://docs.sarvam.ai/_mcp/server
```

## How to work with Claude Code

1. Paste one prompt below at a time. Never ask for the whole app.
2. Use plan mode for steps 3, 4 and 7. Read the plan before accepting it.
3. Don't move on until the step's check passes **on your machine**.
4. Commit, then run `/clear` before the next step. `CLAUDE.md` reloads by itself.
5. If a bug survives two fixes, run `/clear` and paste only the error and the file name.
6. Read `finance.py` and `verify.py` yourself. Judges may ask about them.

With two or more people, one does the backend and one starts step 7 on 26 Dec, using the API in SRS section 10.

---

## Dec 25: the numbers and Sarvam

### Step 1: prove the keys work

> Read CLAUDE.md and docs/SRS.md. Create the backend folder structure, config loading and `sarvam.py`, an async httpx client with timeouts, retries and structured JSON output validated by Pydantic. Then write `scripts/smoke.py`, which makes one real call each to Sarvam 105B and Tavily and prints the results. Build nothing else.

**Check:** `python scripts/smoke.py` prints two real replies.

### Step 2: finance engine

> Build SRS F1 to F7, F10 and section 5: `redact.py`, `finance.py` and the CSV reader. Write the tests first, using samples/expected.json. No LLM calls in this step; unknown merchants become "Other". Include tests for zero surplus, 0% interest, partial months, an empty file and a malicious description.

**Check:** `pytest -q` passes, and the numbers match SRS section 5.

### Step 3: first complete loop

> Build SRS section 7 as a LangGraph graph, run from the command line, with an in-memory checkpointer. Include only the `analyze_spending` and `compare_futures` tools. Implement goal intake, planning with validation (G1, G3, G4, G5), plan approval, execute, verify and finish. Print each event.

**Check:** `python -m resolute.cli "I want a ₹60,000 laptop" samples/statement.csv` ends with verified numbers.

**End of day:** push, send the first hackathon update.

## Dec 26: real tools and recovery

### Step 4: database and recovery

> Add the SRS section 9 tables, the Postgres checkpointer and section 8 recovery. Resume unfinished runs when the server starts. Add tests for A4, A6 and the retry limit.

**Check:** stop the program at the approval, start it again, and it continues.

### Step 5: remaining tools

> Add `search_prices`, `create_reminders`, `draft_email`, `web_research` and `write_report` with the checks in SRS section 6. Add the "Break a tool" switch (G12) by pointing the search client to an unreachable address, so the failure is real. Test A3, A5 and A7.

**Check:** both demo goals finish. With search broken, the app asks for a price and still finishes.

### Step 6: API

> Build SRS section 10 except voice, with SSE from the events table, session cookies and the limits in section 13. Test A10.

**Check:** `curl` creates a goal and shows live events.

**End of day:** push, first social post with a short terminal clip.

## Dec 27: the app goes live

### Step 7: screens

> Build the three screens in SRS section 11 with React, Vite, TypeScript and Tailwind. Use only real API data. Start with a small set of design tokens and show me Home before building the others. Handle loading, empty, error and reconnecting states.

**Check:** the full laptop demo works in a phone-size window.

### Step 8: deploy

> Add one Dockerfile that builds the frontend and serves it from FastAPI. Prepare it for a Render web service with Neon Postgres. Write the README: problem, demo link, architecture diagram, which Sarvam products are used and where, setup steps, limits, and what does not work.

**Check:** A11 passes on your phone using mobile data.

**Decision tonight:** if any P0 test fails, spend 28 Dec fixing it and skip P1 except voice.

## Dec 28: voice and real users

### Step 9: voice

> Add G13 and G14 using the Saaras and Bulbul details in CLAUDE.md. The user must see and edit the transcript before the run starts. Stop recording at 28 seconds.

**Check:** a goal spoken in your language runs, and the reply is spoken back in that language.

### Step 10: test with 3 people

Watch them without helping. Write down where they stop. Then:

> Here are problems from user tests: [paste]. Fix only the top 3, smallest change first.

Choose the track tonight: Stop Procrastinating or Save More Money.

**End of day:** push, second social post with a user's reaction, if they agree.

## Dec 29: win the judging

No new features today.

### Step 11: final check

> Run every acceptance test in SRS section 12. Give me a table with the real result and evidence for each. Then search the repo and git history for secrets, and check the README setup steps from a clean clone.

### Step 12: video, 90 seconds

| Time | Show |
|---|---|
| 0–10s | "You promised yourself a laptop last January." |
| 10–40s | Speak the goal; plan appears; spending and three futures |
| 40–60s | Press "Break the price search"; it recovers live |
| 60–75s | Proof section, reminders file, spoken result |
| 75–90s | Second goal running on the same engine; name and link |

### Submit

- [ ] Final form from Discord sent by 8 PM
- [ ] Repo public, README complete, live link opened just before
- [ ] Update form, both posts and product feedback form sent

## If you fall behind, cut in this order

1. PDF statements and missed-month recalculation
2. Spoken replies
3. `draft_email`
4. `web_research` and `write_report`

Never cut verification, recovery, the futures comparison or the live link.
Keep voice input if you can: 105B, Saaras and Bulbul together earn all 30 product points.
