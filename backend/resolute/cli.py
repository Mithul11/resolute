"""Run one goal from the command line (build plan step 3).

    uv run python -m resolute.cli "I want a ₹60,000 laptop" ../samples/statement.csv \
        --cut "Food delivery=2500" --unused CINEBOX,GYMPASS

Prints every event, asks you to approve the plan, then prints the verified result.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from resolute.config import load_settings
from resolute.graph import Choices, Runner
from resolute.sarvam import SarvamClient, SarvamError
from resolute.statement import StatementError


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
    p = argparse.ArgumentParser(prog="python -m resolute.cli", description="Run one goal.")
    p.add_argument("goal", help="the goal in your own words")
    p.add_argument("statement", nargs="?", help="bank statement CSV")
    p.add_argument("--cut", action="append", type=_cut, default=[],
                   help='monthly cut for a flexible category, such as "Food delivery=2500"')
    p.add_argument("--unused", default="", help="subscriptions you don't use, such as CINEBOX,GYMPASS")
    p.add_argument("--yes", action="store_true", help="approve the plan without asking")
    args = p.parse_args(argv)
    unused = [u.strip().upper() for u in args.unused.split(",") if u.strip()]
    return args, Choices(cuts=dict(args.cut), unused=unused)


def render(event: dict) -> str:
    data = event.get("data", {})
    if event["type"] == "run_finished":
        return f"[run_finished] status={data.get('status')}"
    return f"[{event['type']}] " + json.dumps(data, ensure_ascii=False, default=str)


def _show_approval(req: dict) -> None:
    print(f"\nPlan for: {req['goal']}")
    for t in req["tasks"]:
        after = f" (after {', '.join(t['depends_on'])})" if t["depends_on"] else ""
        print(f"  {t['id']}. {t['title']} [{t['tool']}]{after}\n      done when: {t['done_when']}")
    print("Values used:")
    for v in req["values"]:
        print(f"  {v['name']}: {v['shown']}  ({v['source']})")


async def main(argv: list[str]) -> int:
    args, choices = parse_args(argv)
    statement = Path(args.statement).read_bytes() if args.statement else None
    async with SarvamClient(load_settings()) as llm:
        runner = Runner(llm, on_event=lambda e: print(render(e), flush=True))
        try:
            await runner.start(args.goal, statement, choices)
        except StatementError as exc:
            print(f"Can't read the statement: {exc}")
            return 2
        if runner.awaiting is not None:
            _show_approval(runner.awaiting)
            approved = args.yes or input("\nApprove this plan? [y/N] ").strip().lower() in ("y", "yes")
            await runner.resume(approve=approved)
    result = runner.result or {}
    print(f"\nStatus: {result.get('status')}\n\n{result.get('message', '')}")
    for tid, t in (result.get("tasks") or {}).items():
        checks = ", ".join(f"{e['name']} {'passed' if e['passed'] else 'FAILED'}" for e in t["evidence"])
        print(f"\n{tid} {t['tool']}: {t['status']}" + (f"\n  checks: {checks}" if checks else ""))
    return 0 if result.get("status") == "done" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(asyncio.run(main(sys.argv[1:])))
    except SarvamError as exc:
        print(f"Sarvam error: {exc}")
        sys.exit(3)
    except KeyboardInterrupt:
        sys.exit(130)
