"""Run only the summary step live, N times, and count how each run got its text.

Run from backend/:  uv run python scripts/summary_live.py [N]
The values are calculated by code from samples/statement.csv with the sample choices
(Food delivery cut by 2500, CINEBOX and GYMPASS unused), exactly as a full run does.
Prints every rejected text and the reason code gave. 1 or 2 Sarvam calls per run.
Prints no key.
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from resolute.config import load_settings
from resolute.finance import FuturesInput, analyze_spending, compare_futures
from resolute.narrate import summary_values
from resolute.sarvam import SarvamClient
from resolute.statement import read_statement
from resolute.summary import write_summary

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "statement.csv"


def sample_values() -> dict[str, str]:
    summary = analyze_spending(read_statement(SAMPLE.read_bytes()))
    inp = FuturesInput(monthly_surplus=summary.monthly_surplus,
                       monthly_by_category=summary.monthly_by_category, price=Decimal("60000"),
                       cuts={"Food delivery": Decimal("2500")},
                       unused_subscriptions=summary.recurring_subscriptions)
    futures = compare_futures(inp)
    return summary_values(summary.model_dump(mode="json"), futures.model_dump(mode="json"),
                          inp.model_dump(mode="json"))


async def main(n: int) -> int:
    values = sample_values()
    counts: Counter[str] = Counter()
    async with SarvamClient(load_settings()) as llm:
        for i in range(1, n + 1):
            result = await write_summary(llm, values, "en-IN")
            counts[result.outcome] += 1
            print(f"run {i:2}: {result.outcome}")
            for r in result.rejected:
                print(f"   rejected (attempt {r['attempt']}): {r['reason']}\n     text: {r['text']}")
    print("\n" + ", ".join(f"{k}: {counts[k]}" for k in ("first", "retry", "template")))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)))
