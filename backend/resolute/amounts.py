"""Money facts from the user's own words (G1, CLAUDE.md rule 1).

Price, amount already saved, interest rate and EMI months come only from the
goal text or from the defaults below. The LLM never supplies a number. When the
price is unclear, `problem` holds a question to ask and nothing is guessed.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from pydantic import BaseModel

DEFAULT_SAVED = Decimal("0")
DEFAULT_RATE = Decimal("16")
DEFAULT_TENURE = 12

UNITS = {"k": 1_000, "thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000,
         "lacs": 100_000, "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000}
NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
MONEY = re.compile(
    rf"(?P<cur>₹|\brs\.?|\binr\b)?\s*(?P<num>{NUM})"
    r"(?:\s*(?P<unit>k|thousand|lakhs?|lacs?|crores?|cr)\b)?"
    r"(?P<cur2>\s*(?:rupees|rs\b|inr\b))?",
    re.IGNORECASE,
)
NOT_MONEY_AFTER = re.compile(r"\s*(?:%|percent|per cent|months?|mos?\b|years?|yrs?|days?|weeks?)",
                             re.IGNORECASE)
RATE = re.compile(rf"(?P<num>{NUM})\s*(?:%|percent\b|per cent\b)", re.IGNORECASE)
TENURE = re.compile(r"(?P<num>\d+)\s*-?\s*(?P<unit>months?|mos?|years?|yrs?)\b", re.IGNORECASE)
EMI_WORDS = re.compile(r"\b(?:emi|emis|loan|instal+ments?|tenure|no.cost)\b", re.IGNORECASE)
SAVED_BEFORE = re.compile(
    r"(?:\bsaved|\balready(?:\s+have)?|\bsavings(?:\s+of)?|\bhave(?:\s+saved)?|\bgot)\s*(?:of\s*)?$",
    re.IGNORECASE,
)
SAVED_AFTER = re.compile(r"^\s*(?:saved|already saved|in savings)\b", re.IGNORECASE)


class Money(BaseModel):
    value: Decimal
    start: int
    end: int
    saved: bool = False


class GoalFacts(BaseModel):
    target: Decimal | None
    already_saved: Decimal
    annual_rate_percent: Decimal
    tenure_months: int
    defaults: list[str]  # names of the values that came from code defaults
    problem: str | None = None  # a question for the user; set when something is unclear


def ascii_digits(text: str) -> str:
    """Devanagari and other Unicode digits become 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def _whole(value: Decimal) -> Decimal:
    return value.to_integral_value() if value == value.to_integral_value() else value


def parse_money(text: str) -> list[Money]:
    text = ascii_digits(text)
    found: list[Money] = []
    for m in MONEY.finditer(text):
        num = m.group("num")
        unit = (m.group("unit") or "").lower()
        marked = bool(m.group("cur") or m.group("cur2") or unit)
        value = Decimal(num.replace(",", "")) * UNITS.get(unit, 1)
        if not marked:
            if NOT_MONEY_AFTER.match(text, m.end()):
                continue
            plain_year = "," not in num and "." not in num and 1900 <= value <= 2100
            if value < 1000 or plain_year:
                continue
        saved = bool(SAVED_BEFORE.search(text[max(0, m.start() - 25):m.start()])
                     or SAVED_AFTER.match(text[m.end():]))
        found.append(Money(value=_whole(value), start=m.start(), end=m.end(), saved=saved))
    return found


def extract_facts(text: str) -> GoalFacts:
    from resolute.narrate import format_inr

    clean = ascii_digits(text)
    money = parse_money(clean)
    prices = sorted({m.value for m in money if not m.saved})
    saved = sorted({m.value for m in money if m.saved})
    rates = sorted({_whole(Decimal(m.group("num").replace(",", ""))) for m in RATE.finditer(clean)})
    tenures: set[int] = set()
    if EMI_WORDS.search(clean):
        for m in TENURE.finditer(clean):
            n = int(m.group("num"))
            tenures.add(n * 12 if m.group("unit").lower().startswith("y") else n)

    problem = None
    if not prices:
        problem = "What is the price? Please say it in your goal, for example ₹60,000 or 60k."
    elif len(prices) > 1:
        shown = ", ".join(format_inr(p) for p in prices)
        problem = f"I found more than one price ({shown}). Which one is the price? Please say it once."
    elif len(saved) > 1:
        problem = "I found more than one amount saved. How much have you saved? Please say it once."
    elif len(rates) > 1:
        problem = "I found more than one interest rate. Which one should I use? Please say it once."
    elif len(tenures) > 1:
        problem = "I found more than one EMI length. How many months? Please say it once."

    defaults = []
    if not saved:
        defaults.append("already_saved")
    if not rates:
        defaults.append("annual_rate_percent")
    if not tenures:
        defaults.append("tenure_months")
    return GoalFacts(
        target=prices[0] if len(prices) == 1 else None,
        already_saved=saved[0] if len(saved) == 1 else DEFAULT_SAVED,
        annual_rate_percent=rates[0] if len(rates) == 1 else DEFAULT_RATE,
        tenure_months=next(iter(tenures)) if len(tenures) == 1 else DEFAULT_TENURE,
        defaults=defaults,
        problem=problem,
    )
