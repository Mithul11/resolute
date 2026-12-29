"""Fixed spending categories and the keyword rules that assign them (SRS F3).

Rules are the only categoriser. A description no rule matches is "Other". No
description, redacted or not, is ever sent to an LLM (SRS F3, A8).
"""

from __future__ import annotations

import re

CATEGORIES = (
    "Rent", "Family", "Food delivery", "Groceries", "Subscriptions", "Entertainment",
    "Shopping", "Transport", "Bills", "Bank charges", "Other",
)

# Order matters: the first rule with a matching keyword wins.
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Rent", ("RENT",)),
    ("Family", ("FAMILY",)),
    ("Food delivery", ("QUICKBITE", "TASTYDASH", "SWIGGY", "ZOMATO", "FOOD ORDER")),
    ("Groceries", ("FRESHMART", "BIGBASKET", "BLINKIT", "DMART", "GROCERY", "GROCERIES",
                   "SUPERMARKET", "KIRANA")),
    ("Subscriptions", ("CINEBOX", "GYMPASS", "NETFLIX", "SPOTIFY", "HOTSTAR", "SUBSCRIPTION")),
    ("Entertainment", ("BOOKMYSHOW", "PVR", "INOX", "CINEMA", "MOVIE", "RESTAURANT", "DINING")),
    ("Shopping", ("SHOPKART", "AMAZON", "FLIPKART", "MYNTRA", "AJIO", "SHOPPING")),
    ("Transport", ("CITYCAB", "UBER", "OLA", "RAPIDO", "METRO", "PETROL", "FUEL")),
    ("Bills", ("ELECTRICITY", "MOBILE", "BROADBAND", "RECHARGE", "DTH", "POSTPAID", "BILL")),
    ("Bank charges", ("CHARGE", "CHARGES")),
)

_COMPILED = tuple(
    (category, keyword, re.compile(rf"\b{re.escape(keyword)}\b"))
    for category, keywords in RULES
    for keyword in keywords
)

# Every single word that appears in a rule keyword. Redaction keeps these in transfers.
RULE_WORDS = frozenset(w for _, kws in RULES for kw in kws for w in kw.split())


def match_rule(description: str) -> tuple[str, str] | None:
    """(category, keyword) of the first matching rule, or None."""
    text = description.upper()
    for category, keyword, pattern in _COMPILED:
        if pattern.search(text):
            return category, keyword
    return None
