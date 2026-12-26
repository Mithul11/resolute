"""Festival alert: a festival you chose is within 30 days, so code looks at last time.

Every date comes from app/data/festivals.json, checked against official Government of
India holiday lists (sources in that file and in docs/FESTIVALS.md). Nothing here calls
a model. The person chooses which festivals matter; none is assumed.

For each chosen festival within 30 days, code finds that festival's last date inside a
full month of the statement and compares that month's spending with a usual month (the
average of full months with none of the chosen festivals). With the goal's monthly
saving, code says how much extra can be spent and still keep the goal on track. When the
statement has no earlier date for the festival, it asks for a budget and never guesses.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from app.finance import ZERO, _full_months, _month_key
from app.narrate import format_inr
from app.statement import Transaction

DATA = Path(__file__).resolve().parent / "data" / "festivals.json"
WINDOW_DAYS = 30


@cache
def table() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


def festival_keys() -> list[str]:
    return list(table()["festivals"])


def _dates(key: str) -> list[dict[str, Any]]:
    return sorted(table()["festivals"][key]["dates"], key=lambda d: d["date"])


def _source(entry: dict[str, Any]) -> dict[str, str]:
    return table()["sources"][entry["source"]]


def next_date(key: str, today: date) -> dict[str, Any] | None:
    return next((d for d in _dates(key) if date.fromisoformat(d["date"]) >= today), None)


def catalogue(today: date) -> list[dict[str, Any]]:
    """Every festival we know, with its next date and source, for the person to choose from."""
    out = []
    for key, fest in table()["festivals"].items():
        nxt = next_date(key, today)
        out.append({"key": key, "name": fest["name"], "next_date": nxt and nxt["date"],
                    "listed_as": nxt and nxt["listed_as"], "source": nxt and _source(nxt),
                    "moon_note": fest.get("moon_note")})
    return out


def _money(amount: Decimal | None) -> str | None:
    return None if amount is None else str(amount.quantize(Decimal("0.01")))


def _whole(amount: Decimal) -> str:
    return format_inr(amount.quantize(Decimal("1")))


def _month_name(key: str) -> str:
    return date.fromisoformat(f"{key}-01").strftime("%B %Y")


def festival_alerts(transactions: list[Transaction], chosen: list[str], today: date,
                    monthly_saving: Decimal | None = None,
                    budgets: dict[str, Decimal] | None = None) -> list[dict[str, Any]]:
    """One alert per chosen festival within 30 days. All numbers are worked out here."""
    budgets = budgets or {}
    full, _ = _full_months(transactions) if transactions else ([], [])
    spend: dict[str, Decimal] = defaultdict(lambda: ZERO)
    credit: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for tx in transactions:
        spend[_month_key(tx)] += tx.debit
        credit[_month_key(tx)] += tx.credit
    festival_months = {d["date"][:7] for key in chosen for d in _dates(key)}
    usual_months = [m for m in full if m not in festival_months]
    usual = sum((spend[m] for m in usual_months), ZERO) / len(usual_months) if usual_months else None
    income = sum((credit[m] for m in full), ZERO) / len(full) if full else None
    room = (income - usual - monthly_saving
            if None not in (income, usual, monthly_saving) else None)

    alerts = []
    for key in chosen:
        nxt = next_date(key, today)
        if nxt is None or (date.fromisoformat(nxt["date"]) - today).days > WINDOW_DAYS:
            continue
        fest = table()["festivals"][key]
        name = fest["name"]
        alert: dict[str, Any] = {
            "key": key, "name": name, "date": nxt["date"],
            "days_away": (date.fromisoformat(nxt["date"]) - today).days,
            "listed_as": nxt["listed_as"], "source": _source(nxt), "moon_note": fest.get("moon_note"),
            "last_time": None, "usual_month_spend": _money(usual), "usual_months": usual_months,
            "goal_monthly_saving": _money(monthly_saving),
            "room": None if room is None else _money(max(room, ZERO)), "needs_budget": False, "budget": None,
            "budget_fits": None, "message": "",
        }
        past = [d for d in _dates(key) if d["date"] < nxt["date"] and d["date"][:7] in full]
        if past and usual is not None:
            last = past[-1]
            month = last["date"][:7]
            extra = spend[month] - usual
            alert["last_time"] = {"date": last["date"], "month": month, "month_spend": _money(spend[month]),
                                  "extra": _money(extra)}
            said = (f"Last {name} ({_month_name(month)}) you spent {_whole(spend[month])}, "
                    + (f"{_whole(extra)} more than a usual month." if extra > 0
                       else "no more than a usual month."))
        else:
            alert["needs_budget"] = True
            said = (f"We can't see an earlier {name} in your statement next to a usual month, "
                    "so we won't guess. How much extra do you plan to spend for it?")
        if key in budgets:
            alert["budget"] = _money(budgets[key])
            if room is not None:
                alert["budget_fits"] = budgets[key] <= max(room, ZERO)
        if room is None:
            tail = " Tell us your goal's monthly saving to see how much keeps it on track." \
                if monthly_saving is None else ""
        elif room <= 0:
            tail = (" Your goal already uses all of your usual surplus, so any extra spending this "
                    "month would push it back. One option: keep it close to a usual month.")
        else:
            tail = (f" To keep your goal on track, you can spend up to {_whole(room)} more than a usual "
                    "month.")
        alert["message"] = said + tail
        alerts.append(alert)
    return alerts
