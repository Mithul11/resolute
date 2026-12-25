"""Run only the planner live, N times, and count how each run got its plan.

Run from backend/:  uv run python scripts/planner_live.py [N] [path-for-rejected-plans.json]
Uses the structured goal the live intake returned for "I want a ₹60,000 laptop"
with a statement attached. Spends 1 or 2 Sarvam calls per run. Prints no key.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

from resolute.amounts import extract_facts
from resolute.config import load_settings
from resolute.planner import propose_plan
from resolute.sarvam import SarvamClient

TEXT = "I want a ₹60,000 laptop"
GOAL = {"title": "I want a ₹60,000 laptop", "goal_type": "purchase", "deadline": None, "language": "en-IN",
        "missing_facts": [], "price_text": "₹60,000", "saved_text": None, "item": "laptop"}


async def main(n: int, dump: Path | None) -> int:
    facts = extract_facts(TEXT, price_text=GOAL["price_text"])
    counts: Counter[str] = Counter()
    rejected = []
    async with SarvamClient(load_settings()) as llm:
        for i in range(1, n + 1):
            result = await propose_plan(llm, GOAL, facts, has_statement=True)
            counts[result.outcome] += 1
            tools = [t.tool for t in result.tasks]
            print(f"run {i:2}: {result.outcome:11} {tools}")
            for r in result.rejected:
                print(f"         rejected {[t['tool'] for t in r['tasks']]}: {'; '.join(r['errors'])}")
                print(f"         model's cannot_do: {r['cannot_do']}")
                rejected.append({"run": i, **r})
    print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    if dump:
        dump.write_text(json.dumps(rejected, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    sys.exit(asyncio.run(main(runs, path)))
