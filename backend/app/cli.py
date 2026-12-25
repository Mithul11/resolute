"""Run one goal from the command line.

    uv run python -m app.cli "I want a ₹60,000 laptop" ../samples/statement.csv \
        --cut "Food delivery=2500" --unused CINEBOX,GYMPASS

Prints every event, asks you to approve the plan, then prints the verified result.
On start it first resumes any run the last program left unfinished.

--voice FILE says the goal from a recording (WAV or M4A, at most 28 seconds) in
place of typing it: you see the text Saaras heard and confirm it before anything
runs. --speak saves the summary read aloud by Bulbul as an MP3 in --out.
If either fails, the run still gives its result as text.

--yes approves only the new goal's plan. Resumed runs, typing a price and
releasing a file are always asked. --break-search sends the price search to an
unreachable address, so you can watch recovery (SRS section 8, A5).
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.config import load_settings
from app.db import DatabaseError
from app.persistence import open_persistence, run_async
from app.runner import Answer, Choices, Runner, drive_to_end, resume_unfinished
from app.sarvam import SarvamClient, SarvamError
from app.bulbul import FILENAME as SPEECH_FILE
from app.bulbul import SpeechError, speak
from app.saaras import VoiceError, transcribe
from app.search import TavilyClient
from app.statement import StatementError


def _cut(text: str) -> tuple[str, Decimal]:
    name, sep, amount = text.partition("=")
    try:
        value = Decimal(amount.strip())
    except InvalidOperation:
        value = None
    if not sep or not name.strip() or value is None or not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError(f"use CATEGORY=AMOUNT, such as \"Food delivery=2500\"; got {text!r}")
    return name.strip(), value


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, Choices]:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="Run one goal.")
    p.add_argument("goal", nargs="?", help="the goal in your own words; leave out to only resume")
    p.add_argument("statement", nargs="?", help="bank statement CSV")
    p.add_argument("--cut", action="append", type=_cut, default=[],
                   help='monthly cut for a flexible category, such as "Food delivery=2500"')
    p.add_argument("--unused", default="", help="subscriptions you don't use, such as CINEBOX,GYMPASS")
    p.add_argument("--yes", action="store_true", help="approve the new goal's plan without asking")
    p.add_argument("--break-search", action="store_true",
                   help="test: send the price search to an unreachable address")
    p.add_argument("--out", default="output", help="folder for files you approve (default: output)")
    p.add_argument("--voice", metavar="AUDIO", help="say the goal: a WAV or M4A recording, at most 28 s")
    p.add_argument("--speak", action="store_true", help="save the summary read aloud as an MP3")
    args = p.parse_args(argv)
    if args.voice and args.statement is None:  # with --voice the only positional is the statement
        args.goal, args.statement = None, args.goal
    unused = [u.strip().upper() for u in args.unused.split(",") if u.strip()]
    return args, Choices(cuts=dict(args.cut), unused=unused)


def render(event: dict) -> str:
    data = event.get("data", {})
    if event["type"] == "run_finished":
        return f"[run_finished] status={data.get('status')}"
    return f"[{event['type']}] " + json.dumps(data, ensure_ascii=False, default=str)


def _show_approval(req: dict) -> None:
    print(f"\nPlan for: {req['goal']}")
    if req.get("made_by"):
        print(f"Made by: {req['made_by']}")
    for t in req["tasks"]:
        after = f" (after {', '.join(t['depends_on'])})" if t["depends_on"] else ""
        print(f"  {t['id']}. {t['title']} [{t['tool']}]{after}\n      done when: {t['done_when']}")
    print("Values used:")
    for v in req["values"]:
        print(f"  {v['name']}: {v['shown']}  ({v['source']})")


def _yes(question: str) -> bool:
    return input(question).strip().lower() in ("y", "yes")


async def goal_from_voice(llm: SarvamClient, path: Path) -> str | None:
    """The goal from a recording, confirmed by the user. Typed instead if voice fails."""
    try:
        heard = await transcribe(llm, path.read_bytes(), path.name)
    except (OSError, VoiceError, SarvamError) as exc:
        print(f"Couldn't use the recording: {exc}")
        try:
            typed = input("Type your goal instead (or Enter to stop): ").strip()
        except EOFError:
            typed = ""
        return typed or None
    print(f"\nI heard ({heard.language_code or 'language not detected'}, {heard.seconds:.0f} s):\n  {heard.text}")
    try:
        typed = input("Press Enter to use this goal, or type it the way you meant it: ").strip()
    except EOFError:
        print("No answer, so no run was started.")
        return None
    return typed or heard.text


async def save_speech(llm: SarvamClient, result: dict | None, out_dir: Path) -> Path | None:
    """The summary read aloud, saved as an MP3. On failure, says so; the text result stands."""
    summary = (result or {}).get("summary")
    if not summary:
        print("\nNothing to read aloud: this run has no summary.")
        return None
    try:
        audio = await speak(llm, summary["text"], summary["language"])
    except (SpeechError, SarvamError) as exc:
        print(f"\nCouldn't read the summary aloud ({exc}). The text above is the full result.")
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / SPEECH_FILE
    path.write_bytes(audio)
    print(f"\nSaved the summary read aloud: {path}")
    return path


def make_answer(auto_yes_plan: bool) -> Answer:
    """Replies to pauses. auto_yes_plan approves a plan only; nothing else is ever automatic."""
    def answer(req: dict) -> dict | None:
        kind = req.get("kind", "plan")
        try:
            if kind == "price":
                print(f"\nThe price search failed: {req['reason']}")
                if req.get("again"):
                    print("I couldn't read one price in your last answer.")
                return {"price": input(f"{req['question']}\nPrice (or Enter to continue without): ")}
            if kind == "release":
                print(f"\nReady to release {req['filename']}: {req['events']} reminders "
                      f"({req['plan']}), {req['monthly']} each, {req['first']} to {req['last']}.")
                if req.get("waiting"):
                    print("\n" + "\n".join(req["waiting"]))
                return {"approve": _yes("Start now: release this calendar file? [y/N] ")}
            _show_approval(req)
            return {"approve": auto_yes_plan or _yes("\nApprove this plan? [y/N] ")}
        except EOFError:  # no one to ask: leave the run waiting
            print("\nNo answer, so the run is left waiting. Run the command again to answer.")
            return None
    return answer


def write_released(result: dict | None, out_dir: Path) -> list[Path]:
    """Write files the user approved for release, and only those."""
    written = []
    for tid, t in ((result or {}).get("tasks") or {}).items():
        if t.get("release") != "approved":
            continue
        output = result["outputs"][f"{tid}:{t['attempt']}"]
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / Path(output["filename"]).name
        path.write_bytes(output["ics"].encode("utf-8"))
        written.append(path)
    return written


def _print_result(result: dict | None, out_dir: Path) -> None:
    result = result or {}
    print(f"\nStatus: {result.get('status')}\n\n{result.get('message', '')}")
    for tid, t in (result.get("tasks") or {}).items():
        checks = ", ".join(f"{e['name']} {'passed' if e['passed'] else 'FAILED'}" for e in t["evidence"])
        print(f"\n{tid} {t['tool']}: {t['status']} (attempt {t['attempt']})"
              + (f"\n  checks: {checks}" if checks else ""))
    for path in write_released(result, out_dir):
        print(f"\nSaved {path}")


async def main(argv: list[str]) -> int:
    args, choices = parse_args(argv)
    statement = Path(args.statement).read_bytes() if args.statement else None
    settings = load_settings()
    show = lambda e: print(render(e), flush=True)  # noqa: E731
    out_dir = Path(args.out)
    search = TavilyClient(settings)
    async with open_persistence(settings.database_url) as (store, saver, saved):
        if not saved:
            print("No DATABASE_URL in .env: this run is kept in memory and can't be resumed.")
        async with SarvamClient(settings) as llm:
            unfinished = store.unfinished_goals() if saved else []
            if unfinished:
                print(f"Resuming {len(unfinished)} unfinished run(s) from last time.")
            for resumed in await resume_unfinished(llm, store, saver, on_event=show, search=search,
                                                   answer=make_answer(False)):  # never --yes
                _print_result(resumed.result, out_dir)
            if args.voice:
                args.goal = await goal_from_voice(llm, Path(args.voice))
                if args.goal is None:
                    return 1
            if args.goal is None:
                return 0
            runner = Runner(llm, store=store, checkpointer=saver, on_event=show, search=search)
            try:
                await runner.start(args.goal, statement, choices, break_search=args.break_search)
            except StatementError as exc:
                print(f"Can't read the statement: {exc}")
                return 2
            await drive_to_end(runner, make_answer(args.yes))
            if runner.awaiting is None:
                _print_result(runner.result, out_dir)
                if args.speak:
                    await save_speech(llm, runner.result, out_dir)
    if runner.awaiting is not None:
        return 1
    return 0 if (runner.result or {}).get("status") == "done" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(run_async(main(sys.argv[1:])))
    except SarvamError as exc:
        print(f"Sarvam error: {exc}")
        sys.exit(3)
    except (DatabaseError, ValueError) as exc:  # messages never hold DATABASE_URL
        print(f"Database error: {exc}")
        sys.exit(4)
    except KeyboardInterrupt:
        print("\nStopped. Run the command again to resume unfinished runs.")
        sys.exit(130)
