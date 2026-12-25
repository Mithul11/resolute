"""Remove personal data from statement text before it is stored or sent anywhere (SRS F2).

Removes UPI IDs, card numbers, account numbers, phone numbers and people's names
in transfers. Errs towards removing too much: in a transfer, any word that is not
a known merchant, category word or banking code is treated as a name.
"""

from __future__ import annotations

import re

from resolute.categories import RULE_WORDS

UPI_ID = re.compile(r"[\w.\-]+@[A-Za-z][A-Za-z0-9]*\b")
ACCOUNT_LABELLED = re.compile(
    r"\b(A/C|ACCT|ACC|ACCOUNT)(\s*NO\.?)?(\s*[:\-]?\s*)X*\d{4,18}\b", re.IGNORECASE
)
CARD_GROUPED = re.compile(r"(?<![\dX])(?:[\dX]{4}[\s-]){3}\d{4}(?!\d)", re.IGNORECASE)
CARD_MASKED = re.compile(r"(?<![\dX])X{6,15}\d{4}(?!\d)", re.IGNORECASE)
LONG_DIGITS = re.compile(r"(?<!\d)\d{9,19}(?!\d)")
PHONE = re.compile(r"(?<![\d+])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")

TRANSFER_PREFIXES = ("UPI", "IMPS", "NEFT", "RTGS", "TRANSFER", "TRF", "FT")
BANKING_WORDS = frozenset({
    *TRANSFER_PREFIXES, "P2A", "P2M", "REF", "CR", "DR", "TO", "FROM", "BY", "A/C", "ACCT",
    "PAYMENT", "ORDER", "RIDE", "SUPPORT", "REFUND", "FOOD", "SALARY", "NO",
})
KEEP_WORDS = RULE_WORDS | BANKING_WORDS
PLACEHOLDER = re.compile(r"^\[(NAME|PHONE|ACCOUNT|CARD|UPI_ID)\]$")
NAME_AFTER = re.compile(r"\b(TO|FROM|BY)\b((?:\s+[A-Za-z][A-Za-z.']*)+)", re.IGNORECASE)


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _long_digits(match: re.Match[str]) -> str:
    digits = match.group(0)
    if 13 <= len(digits) <= 19 and _luhn_ok(digits):
        return "[CARD]"
    return "[ACCOUNT]"


def _is_kept(word: str) -> bool:
    return (word.upper() in KEEP_WORDS or bool(PLACEHOLDER.match(word))
            or word.isdigit())


def _redact_segment(segment: str) -> str:
    words = segment.split()
    if not words or all(_is_kept(w) for w in words):
        return segment
    return "[NAME]"


def _redact_names_after(match: re.Match[str]) -> str:
    keyword, tail = match.group(1), match.group(2)
    words = tail.split()
    out: list[str] = []
    for word in words:
        if _is_kept(word):
            out.append(word)
        elif not out or out[-1] != "[NAME]":
            out.append("[NAME]")
    return f"{keyword} {' '.join(out)}"


def _redact_transfer_names(text: str) -> str:
    upper = text.upper()
    for prefix in TRANSFER_PREFIXES:
        for sep in ("/", "-"):
            if upper.startswith(prefix + sep):
                parts = text.split(sep)
                return sep.join([parts[0], *(_redact_segment(p) for p in parts[1:])])
        if upper.startswith(prefix + " ") or upper == prefix:
            return NAME_AFTER.sub(_redact_names_after, text)
    return text


def redact(text: str) -> str:
    """Return the text with personal data replaced by [PLACEHOLDERS]. Idempotent."""
    out = UPI_ID.sub("[UPI_ID]", text)
    out = ACCOUNT_LABELLED.sub(lambda m: f"{m.group(1)}{m.group(2) or ''}{m.group(3)}[ACCOUNT]", out)
    out = CARD_GROUPED.sub("[CARD]", out)
    out = CARD_MASKED.sub("[CARD]", out)
    out = PHONE.sub("[PHONE]", out)
    out = LONG_DIGITS.sub(_long_digits, out)
    return _redact_transfer_names(out)
