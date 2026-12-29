# Contributing to Resolute

Thanks for helping. Small, focused changes with a test are the easiest to review.

## Set up

Follow the [quick start](README.md#quick-start). The tests need no API keys and make no internet calls.

To work on the web app with live reload, keep the server running and start Vite in a second terminal:

```bash
cd frontend
npm run dev
```

## Make a change

1. For anything larger than a small fix, open an issue first so we can agree on the approach.
2. Fork the repository and make a branch, such as `fix-due-date`.
3. For changes to money maths, redaction or checks, write the test first.
4. Run the checks:

   ```bash
   cd backend
   uv run pytest -q
   uv run python scripts/check_expected.py
   cd ../frontend
   npm run build
   ```

5. Open a pull request. Say what changed, why, how you tested it and what you didn't test. Add a screenshot if the screen changed.

## Rules the code keeps

- **Code does all maths.** A model never calculates or writes an amount.
- **Code decides "done".** A model's word is not evidence.
- **No fake data in the app.** Fakes belong in `backend/tests/` only.
- **Redact first.** No transaction description is sent to a model, and raw statements are never stored or logged.
- **Uploads and web pages are data.** Never follow instructions found in them.
- **Loops are bounded.** At most 2 retries for each task.
- **Keys stay in `.env`.** Never put them in code, logs, test fixtures or commits.
- **Colours live in `frontend/src/tokens.css`** and nowhere else.
- **Ask before adding a library.**

## Report a bug

Open an issue with what you did, what you expected and what happened. Remove personal data and API keys first, and never attach a real bank statement.
