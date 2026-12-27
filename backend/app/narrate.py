"""The summary: the LLM writes words with {placeholders}; code fills in every number.

Any digit the LLM typed, or any placeholder we don't know, rejects its text and
the fixed template is used instead (SRS section 6, project rule 1).
Code ranks the expenses: {top_expenses} holds the top three in order. A sentence
that ranks anything must use it and no other names, so the LLM can't re-rank.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
RANKING = re.compile(r"\b(?:largest|biggest|highest|greatest|top|main|most|major|followed by|"
                     r"second|third)\b", re.IGNORECASE)
# Phrases that use a ranking word without ranking anything. Removed before RANKING is
# searched, so "at most {cut_spending_time}" passes but "at most, Rent is the largest" doesn't.
HARMLESS = re.compile(r"\bat (?:the )?most\b|\btop(?:s|ped|ping)? up\b|"
                      r"\b(?:second|third) (?:option|future|way|choice|path|plan)s?\b", re.IGNORECASE)
SENTENCE = re.compile(r"[^.!?;]+[.!?;]?")
NAMES = ("subscriptions_found",)  # placeholders holding names that must never be ranked
TOP_N = 3

TEMPLATE = (
    "You earn {monthly_income} a month and spend {monthly_spend}, which leaves {monthly_surplus}. "
    "Your biggest monthly expenses are {top_expenses}. "
    "The goal costs {price} and you still need {remaining}. "
    "If you change nothing and save {change_nothing_monthly} a month, it takes {change_nothing_time}. "
    "With the cuts you chose ({cut_total} a month), you save {cut_spending_monthly} a month "
    "and it takes {cut_spending_time}. "
    "On EMI at {emi_rate} for {emi_tenure}, you pay {emi_monthly} a month, {emi_total_paid} in all, "
    "which is {emi_extra_interest} of extra interest; this EMI {emi_fits} your monthly surplus."
)


def format_inr(amount: Decimal) -> str:
    """₹ with Indian digit grouping, paise only when not whole: ₹1,20,000 or ₹5,443.85."""
    value = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if value < 0 else ""
    whole, _, paise = f"{abs(value):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    grouped = ",".join([*groups, tail])
    return f"{sign}₹{grouped}" + ("" if paise == "00" else f".{paise}")


def months_text(months: int | None) -> str:
    if months is None:
        return "never at this rate"
    return "1 month" if months == 1 else f"{months} months"


NOT_YOU = re.compile(r"\b(the user|users?'s?|they|their|them|he|she|his|her)\b", re.IGNORECASE)


def fill(text: str, values: dict[str, str]) -> tuple[str | None, str | None]:
    """(filled text, None) or (None, reason it was rejected)."""
    if not text.strip():
        return None, "the summary was empty"
    names = PLACEHOLDER.findall(text)
    unknown = sorted(set(names) - values.keys())
    if unknown:
        return None, f"the summary used unknown placeholders: {', '.join(unknown)}"
    rest = PLACEHOLDER.sub("", text)
    if any(c.isdigit() for c in rest):
        return None, "the summary typed a number itself instead of using a placeholder"
    if "{" in rest or "}" in rest:
        return None, "the summary had a broken placeholder"
    if NOT_YOU.search(rest):
        return None, 'the summary talked about "the user" or "they"; speak to the person as "you"'
    for sentence in SENTENCE.findall(text):
        used = PLACEHOLDER.findall(sentence)
        if "top_expenses" in used and any(n in used for n in NAMES):
            return None, "the summary put other names in the list of top expenses"
        if RANKING.search(HARMLESS.sub("", PLACEHOLDER.sub("", sentence))):
            used = PLACEHOLDER.findall(sentence)
            if "top_expenses" not in used or any(n in used for n in NAMES):
                return None, ("the summary ranked something itself; only {top_expenses}, "
                              "ordered by code, may rank expenses")
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], text), None


def template(values: dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], TEMPLATE)


def top_expenses(analysis: dict) -> list[tuple[str, Decimal]]:
    """The biggest monthly expense categories, largest first (ties by name). Code ranks them."""
    monthly = [(name, Decimal(str(amount))) for name, amount in analysis["top_categories"]]
    ranked = sorted((x for x in monthly if x[1] > 0), key=lambda x: (-x[1], x[0]))
    return ranked[:TOP_N]


def _and_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def summary_values(analysis: dict, futures: dict, inputs: dict) -> dict[str, str]:
    """Every value the summary may show, already formatted by code.

    Only calculated numbers, category names and subscription merchants from our
    rules. No transaction description is ever included.
    """
    d = Decimal
    top = top_expenses(analysis)
    subs = sorted({r["merchant"] for r in analysis["recurring_subscriptions"]})
    emi = futures["emi"]
    return {
        "monthly_income": format_inr(d(analysis["monthly_income"])),
        "monthly_spend": format_inr(d(analysis["monthly_spend"])),
        "monthly_surplus": format_inr(d(analysis["monthly_surplus"])),
        "top_expenses": _and_list([f"{n} ({format_inr(a)})" for n, a in top]) if top else "none found",
        "subscriptions_found": ", ".join(subs) if subs else "none found",
        "price": format_inr(d(inputs["price"])),
        "already_saved": format_inr(d(inputs["already_saved"])),
        "remaining": format_inr(d(futures["remaining"])),
        "change_nothing_monthly": format_inr(d(futures["change_nothing"]["monthly"])),
        "change_nothing_time": months_text(futures["change_nothing"]["months"]),
        "cut_spending_monthly": format_inr(d(futures["cut_spending"]["monthly"])),
        "cut_spending_time": months_text(futures["cut_spending"]["months"]),
        "cut_total": format_inr(d(futures["cut_spending"]["total_cut"])),
        "emi_monthly": format_inr(d(emi["emi"])),
        "emi_tenure": months_text(emi["tenure_months"]),
        "emi_rate": f"{d(emi['annual_rate_percent']).normalize():f}%",
        "emi_extra_interest": format_inr(d(emi["extra_interest"])),
        "emi_total_paid": format_inr(d(emi["total_paid"])),
        "emi_fits": "fits within" if emi["fits_in_surplus"] else "is more than",
    }


# ---------- Cost of waiting: code-written, kind and factual ----------

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")


def month_year(iso: str) -> str:
    year, month, _ = iso.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def waiting_lines(waiting: dict | None) -> list[str]:
    """Start now beside start later, for 1, 3 and 6 months. Empty when not shown."""
    if not waiting:
        return []
    options = waiting["options"]
    lines = [f"Start now or later? {options[0]['assumption']}",
             f"  Start now:          goal reached in {month_year(options[0]['start_now_finish'])}"]
    for o in options:
        d = o["delay_months"]
        label = f"Start in {d} month{'s' if d > 1 else ''}:"
        line = f"  {label:<20}goal reached in {month_year(o['start_later_finish'])}"
        if o["avoidable_spending"] is not None:
            line += (f", with {format_inr(Decimal(o['avoidable_spending']))} of avoidable "
                     "spending in the meantime")
        lines.append(line)
    lines.append("Either way the plan works. Starting now finishes sooner.")
    return lines
