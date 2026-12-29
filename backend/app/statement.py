"""CSV statement reader (SRS F1). Descriptions are redacted as they are read,
so the raw statement never leaves this module."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel

from app.redact import redact
from app.statement_format import FormatError, Table, find_table

EXPECTED = "date, description, debit, credit, balance (optional)"
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
DATE_FORMATS = (  # the day always comes before the month, as Indian banks write it
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d %b %Y", "%d-%b-%Y", "%d/%b/%Y", "%d %B %Y",
    "%d/%m/%y", "%d-%m-%y", "%d-%b-%y", "%d %b %y", "%d/%b/%y",
)


class StatementError(ValueError):
    """The file can't be used. The message is safe to show and names the expected columns."""


class Transaction(BaseModel):
    date: date
    description: str  # already redacted
    debit: Decimal
    credit: Decimal
    balance: Decimal | None = None


def _fail(problem: str) -> StatementError:
    return StatementError(f"{problem} Please upload a CSV with the columns: {EXPECTED}.")


def _parse_date(value: str, line: int) -> date:
    text = re.sub(r"[T\s]+\d{1,2}:\d{2}.*$", "", value.strip())  # a time after the date isn't needed
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise _fail(f"In row {line}, the date '{text[:20]}' is not a valid date.")


def _parse_amount(value: str | None, line: int, signed: bool = False) -> Decimal:
    text = re.sub(r"(?i)^\s*(₹|rs\.?|inr)\s*|\s*(dr|cr)\.?\s*$", "", value or "").replace(",", "").strip()
    if text in ("", "-", "--"):
        return Decimal("0")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise _fail(f"In row {line}, the amount '{text[:20]}' is not a number.") from None
    if not amount.is_finite():
        raise _fail(f"In row {line}, the amount '{text[:20]}' is not a number.")
    if amount < 0 and not signed:
        raise _fail(f"In row {line}, a negative amount was found; use the debit column instead.")
    return amount


def _balance(value: str, line: int) -> Decimal | None:
    """The balance isn't used in any total, so an unusual one is left out, not refused."""
    try:
        return _parse_amount(value, line, signed=True) if value else None
    except StatementError:
        return None


def _money(table: Table, row: list[str], line: int) -> tuple[Decimal, Decimal]:
    """(money out, money in) from two columns, or from one amount with Dr/Cr or a minus sign."""
    if "amount" not in table.columns:
        return _parse_amount(table.cell(row, "debit"), line), _parse_amount(table.cell(row, "credit"), line)
    text = table.cell(row, "amount")
    amount = _parse_amount(text, line, signed=True)
    side = table.cell(row, "direction") or text
    if mark := re.search(r"(?i)\b(dr|debit|cr|credit)\b|(?<=\d)(dr|cr)\b", side):
        out = mark.group(0).lower().startswith("d")
    elif table.signed:
        out = amount < 0
    else:
        raise _fail(f"In row {line}, we can't tell whether the money went in or out.")
    return (abs(amount), Decimal("0")) if out else (Decimal("0"), abs(amount))


def read_statement(data: bytes) -> list[Transaction]:
    if len(data) > MAX_BYTES:
        raise _fail("The file is larger than 2 MB.")
    try:
        table = find_table(data)
    except FormatError as exc:
        raise _fail(str(exc)) from None

    rows: list[Transaction] = []
    for line, row in table.rows:
        if table.is_note(row):  # an opening balance or a total, not a payment
            continue
        if len(rows) >= MAX_ROWS:
            raise _fail("The file has more than 5,000 rows.")
        debit, credit = _money(table, row, line)
        if debit == 0 and credit == 0:
            raise _fail(f"In row {line}, there is no debit or credit amount.")
        rows.append(Transaction(
            date=_parse_date(table.cell(row, "date"), line),
            description=redact(table.cell(row, "description")),
            debit=debit,
            credit=credit,
            balance=_balance(table.cell(row, "balance"), line),
        ))
    if not rows:
        raise _fail("The file has no transactions.")
    return rows
