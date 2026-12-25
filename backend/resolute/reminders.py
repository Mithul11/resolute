"""The savings-plan calendar file (create_reminders, SRS section 6).

One all-day event on the 1st of each month of the plan, starting next month
(India time). Written by hand to RFC 5545: CRLF line ends, lines folded at 75
bytes, text escaped. verify.py reads it back with the icalendar library.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from resolute.narrate import format_inr

IST = timezone(timedelta(hours=5, minutes=30))
MAX_EVENTS = 60
FILENAME = "resolute-savings-plan.ics"


class PlanError(ValueError):
    """There is no plan to remind about. The message is safe to show."""


def savings_plan(futures: dict) -> dict:
    """The plan the reminders follow: cut spending if the user chose cuts, else change nothing."""
    cut = futures["cut_spending"]
    use_cut = Decimal(cut["total_cut"]) > 0
    chosen = cut if use_cut else futures["change_nothing"]
    if chosen["months"] is None:
        raise PlanError("The plan never reaches the goal, so there is nothing to remind you about.")
    if chosen["months"] > MAX_EVENTS:
        raise PlanError(f"The plan takes {chosen['months']} months; reminders stop at {MAX_EVENTS}.")
    return {"kind": "cut_spending" if use_cut else "change_nothing",
            "monthly": chosen["monthly"], "months": chosen["months"]}


def first_month(now: datetime) -> date:
    today = now.astimezone(IST).date()
    return date(today.year + 1, 1, 1) if today.month == 12 else date(today.year, today.month + 1, 1)


def add_months(start: date, k: int) -> date:
    month = start.month - 1 + k
    return date(start.year + month // 12, month % 12 + 1, 1)


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Split a content line into pieces of at most 75 bytes, never inside a character."""
    parts, current, limit = [], "", 75
    for ch in line:
        if len((current + ch).encode("utf-8")) > limit:
            parts.append(current)
            current, limit = ch, 74  # continuation lines start with a space
        else:
            current += ch
    parts.append(current)
    return "\r\n ".join(parts)


def build_ics(goal_id: str, item: str, plan: dict, first: date, stamp: datetime) -> str:
    monthly = format_inr(Decimal(plan["monthly"]))
    n = plan["months"]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Resolute//Savings plan//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    dtstamp = stamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for k in range(n):
        day = add_months(first, k)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uuid5(NAMESPACE_URL, f'resolute/{goal_id}/{k}')}@resolute",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            "SUMMARY:" + _escape(f"Save {monthly} for your {item} (month {k + 1} of {n})"),
            "DESCRIPTION:" + _escape(f"Resolute savings plan: put {monthly} aside this month. "
                                     "This is a reminder, not financial advice."),
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
