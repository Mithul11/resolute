"""Print expected vs actual for every number in samples/expected.json (SRS A1).

Run from backend/:  uv run python scripts/check_expected.py
Exits 1 if any number differs.
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

from resolute.finance import FuturesInput, analyze_spending, compare_futures, to_display
from resolute.statement import read_statement

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def flatten(node, path=""):
    """Yield (path, number) for every number in the JSON, lists included."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from flatten(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from flatten(value, f"{path}[{i}]")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node


def actual_values(expected: dict) -> tuple[dict, dict]:
    s = analyze_spending(read_statement((SAMPLES / "statement.csv").read_bytes()))
    goal, fut = expected["goal"], expected["futures"]
    f = compare_futures(FuturesInput(
        monthly_surplus=s.monthly_surplus,
        monthly_by_category=s.monthly_by_category,
        price=Decimal(str(goal["price"])),
        already_saved=Decimal(str(goal["already_saved"])),
        cuts={"Food delivery": Decimal(str(fut["cut_spending"]["food_delivery_cut"]))},
        unused_subscriptions=s.recurring_subscriptions,
        annual_rate_percent=Decimal(str(fut["emi"]["annual_rate_percent"])),
        tenure_months=fut["emi"]["tenure_months"],
    ))
    values = {
        "months_in_statement": s.months_count,
        "monthly_income": s.monthly_income,
        "monthly_spend": s.monthly_spend,
        "monthly_surplus": s.monthly_surplus,
        **{f"monthly_by_category.{k}": v for k, v in s.monthly_by_category.items()},
        **{f"recurring_subscriptions[{i}].amount": r.amount for i, r in enumerate(s.recurring_subscriptions)},
        "goal.price": f.remaining + Decimal(str(goal["already_saved"])),
        "goal.already_saved": Decimal(str(goal["already_saved"])),  # an input, echoed
        "futures.change_nothing.monthly": f.change_nothing.monthly,
        "futures.change_nothing.months": f.change_nothing.months,
        "futures.cut_spending.food_delivery_cut": f.cut_spending.cuts["Food delivery"],
        "futures.cut_spending.subscriptions_cut": f.cut_spending.subscriptions_cut,
        "futures.cut_spending.monthly": f.cut_spending.monthly,
        "futures.cut_spending.months": f.cut_spending.months,
        "futures.emi.annual_rate_percent": f.emi.annual_rate_percent,
        "futures.emi.tenure_months": f.emi.tenure_months,
        "futures.emi.emi": to_display(f.emi.emi),
        "futures.emi.total_paid": to_display(f.emi.total_paid),
        "futures.emi.extra_interest": to_display(f.emi.extra_interest),
    }
    merchants = {f"recurring_subscriptions[{i}].merchant": r.merchant
                 for i, r in enumerate(s.recurring_subscriptions)}
    return values, merchants


def main() -> int:
    expected = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))
    actual, merchants = actual_values(expected)
    rows, failures = [], 0
    for path, want in flatten(expected):
        got = actual.get(path)
        ok = got is not None and Decimal(str(got)) == Decimal(str(want))
        failures += not ok
        rows.append((path, str(want), "MISSING" if got is None else str(got), "yes" if ok else "NO"))
    for i, sub in enumerate(expected["recurring_subscriptions"]):
        path = f"recurring_subscriptions[{i}].merchant"
        got = merchants.get(path)
        ok = got == sub["merchant"]
        failures += not ok
        rows.append((path, sub["merchant"], got or "MISSING", "yes" if ok else "NO"))
    header = ("Value", "Expected", "Actual", "Match")
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(4)]

    def line(r):
        return "| " + " | ".join(c.ljust(w) for c, w in zip(r, widths)) + " |"

    print(line(header))
    print("|" + "|".join("-" * (w + 2) for w in widths) + "|")
    for r in rows:
        print(line(r))
    print(f"\n{len(rows) - failures} of {len(rows)} match.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
