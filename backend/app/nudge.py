"""Spending nudge: a category 30% or more above your own usual month.

Code only, no model. The latest full month of the statement is compared, category by
category, with the average of the earlier full months. Each nudge states the fact and
one option, in fixed words that never scold. A category with no earlier spending is not
nudged: there is no usual month to compare with.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from app.finance import ZERO, _full_months, _month_key, categorise
from app.festivals import table
from app.narrate import format_inr
from app.statement import Transaction

THRESHOLD = Decimal("0.30")


def _whole(amount: Decimal) -> str:
    return format_inr(amount.quantize(Decimal("1")))


def _month_name(key: str) -> str:
    return date.fromisoformat(f"{key}-01").strftime("%B %Y")


def nudges(transactions: list[Transaction], chosen_festivals: list[str] | None = None) -> dict[str, Any]:
    full, _ = _full_months(transactions) if transactions else ([], [])
    if len(full) < 2:
        return {"month": full[-1] if full else None, "usual_months": [], "items": [], "festival_note": None,
                "note": "The statement needs at least two full months to know your usual month."}
    latest, earlier = full[-1], full[:-1]
    by_month: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for tx in transactions:
        if tx.debit > 0:
            by_month[_month_key(tx)][categorise(tx.description)] += tx.debit
    items = []
    for category in sorted(by_month[latest]):
        now = by_month[latest][category]
        usual = sum((by_month[m][category] for m in earlier), ZERO) / len(earlier)
        if usual <= 0 or now < usual * (1 + THRESHOLD):
            continue
        percent = ((now - usual) / usual * 100).to_integral_value(rounding=ROUND_FLOOR)
        items.append({
            "category": category, "this_month": str(now.quantize(Decimal("0.01"))),
            "usual": str(usual.quantize(Decimal("0.01"))), "percent_above": int(percent),
            "fact": (f"You spent {_whole(now)} on {category} in {_month_name(latest)}, "
                     f"{percent}% more than your usual {_whole(usual)}."),
            "option": f"One option: set a {_whole(usual)} limit for {category} next month.",
        })
    items.sort(key=lambda i: i["percent_above"], reverse=True)
    names = [table()["festivals"][k]["name"] for k in chosen_festivals or []
             if any(d["date"][:7] == latest for d in table()["festivals"][k]["dates"])]
    note = (f"{_month_name(latest)} had {', '.join(names)}, which may explain some of this."
            if names and items else None)
    return {"month": latest, "usual_months": earlier, "items": items, "festival_note": note, "note": None}
