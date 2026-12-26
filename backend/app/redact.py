"""Remove personal data from statement text before it is stored or sent anywhere (SRS F2).

Removes UPI IDs, card numbers, account numbers, phone numbers and people's names
in transfers. Errs towards removing too much: in a transfer, any word that is not
a known merchant, category word or banking code is treated as a name.
"""

from __future__ import annotations

import re

from app.categories import RULE_WORDS

UPI_ID = re.compile(r"[\w.\-]+@[A-Za-z][A-Za-z0-9]*\b")
ACCOUNT_LABELLED = re.compile(
    r"\b(A/C|ACCT|ACC|ACCOUNT)(\s*NO\.?)?(\s*[:\-]?\s*)X*\d{4,18}\b", re.IGNORECASE
)
CARD_GROUPED = re.compile(r"(?<![\dX])(?:[\dX]{4}[\s-]){3}\d{4}(?!\d)", re.IGNORECASE)
CARD_MASKED = re.compile(r"(?<![\dX])X{6,15}\d{4}(?!\d)", re.IGNORECASE)
LONG_DIGITS = re.compile(r"(?<!\d)\d{9,19}(?!\d)")
PHONE = re.compile(r"(?<![\d+])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")

# Any of these words anywhere in a description marks it as a transfer between people.
TRANSFER_WORDS = frozenset({
    "UPI", "IMPS", "NEFT", "RTGS", "TRANSFER", "TRF", "FT", "MMT", "DEP", "DEPOSIT",
    "CHQ", "CHEQUE", "CLG",
})
DIRECTION_WORDS = frozenset({"TO", "FROM", "BY", "PAID"})
BANKING_WORDS = frozenset({
    *TRANSFER_WORDS, *DIRECTION_WORDS, "P2A", "P2M", "REF", "CR", "DR", "A/C", "ACCT",
    "PAYMENT", "PAY", "ORDER", "RIDE", "SUPPORT", "REFUND", "FOOD", "SALARY", "NO", "CASH",
    "ATM", "WITHDRAWAL", "SELF", "CREDIT", "DEBIT",
})
KEEP_WORDS = RULE_WORDS | BANKING_WORDS
# A word is letters (digits allowed after the first letter); A/C and placeholders are one word.
WORD = re.compile(r"\[[A-Z_]+\]|\bA/C\b|[A-Za-z][A-Za-z0-9.']*", re.IGNORECASE)
NAME_RUN = re.compile(r"\[NAME\](?:\s+\[NAME\])+")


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
    return (word.upper() in KEEP_WORDS or word.startswith("[")
            or any(c.isdigit() for c in word))


def _upi_id(match: re.Match[str]) -> str:
    """Replace a UPI ID, but keep known words glued to it with '-' (UPI-SWIGGY-swiggy@ybl)."""
    local, handle = match.group(0).split("@", 1)
    pieces = local.split("-")
    kept: list[str] = []
    while len(pieces) > 1 and pieces[0].upper() in KEEP_WORDS:
        kept.append(pieces.pop(0))
    return "-".join([*kept, "[UPI_ID]"])


def _redact_words(text: str) -> str:
    out = WORD.sub(lambda m: m.group(0) if _is_kept(m.group(0)) else "[NAME]", text)
    return NAME_RUN.sub("[NAME]", out)


def _redact_names(text: str) -> str:
    """In a transfer, every unknown word is treated as a name.

    A transfer word anywhere (UPI, NEFT, IMPS, DEP...) makes the whole description
    suspect. Without one, only words after TO / FROM / BY are suspect.
    """
    words = [w.upper() for w in WORD.findall(text)]
    if any(w in TRANSFER_WORDS for w in words):
        return _redact_words(text)
    direction = next((m for m in WORD.finditer(text) if m.group(0).upper() in DIRECTION_WORDS), None)
    if direction:
        return text[:direction.end()] + _redact_words(text[direction.end():])
    return text


def redact_numbers(text: str) -> str:
    """Replace UPI IDs and account, card, phone and long numbers. Idempotent.

    For free text the user typed or said (goals, tasks). The name rule in redact()
    is for bank descriptions: on free text it would turn "by Friday" into "by [NAME]".
    """
    out = UPI_ID.sub(_upi_id, text)
    out = ACCOUNT_LABELLED.sub(lambda m: f"{m.group(1)}{m.group(2) or ''}{m.group(3)}[ACCOUNT]", out)
    out = CARD_GROUPED.sub("[CARD]", out)
    out = CARD_MASKED.sub("[CARD]", out)
    out = PHONE.sub("[PHONE]", out)
    return LONG_DIGITS.sub(_long_digits, out)


def redact(text: str) -> str:
    """Return the bank description with personal data replaced by [PLACEHOLDERS]. Idempotent."""
    return _redact_names(redact_numbers(text))
