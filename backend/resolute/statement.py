"""CSV statement reader (SRS F1). Descriptions are redacted as they are read,
so the raw statement never leaves this module."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel

from resolute.redact import redact

REQUIRED_COLUMNS = ("date", "description", "debit", "credit")
EXPECTED = "date, description, debit, credit, balance (optional)"
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")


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
    text = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise _fail(f"In row {line}, the date '{text[:20]}' is not a valid date.")


def _parse_amount(value: str | None, line: int) -> Decimal:
    text = (value or "").strip().replace(",", "")
    if not text:
        return Decimal("0")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise _fail(f"In row {line}, the amount '{text[:20]}' is not a number.") from None
    if not amount.is_finite():
        raise _fail(f"In row {line}, the amount '{text[:20]}' is not a number.")
    if amount < 0:
        raise _fail(f"In row {line}, a negative amount was found; use the debit column instead.")
    return amount


def read_statement(data: bytes) -> list[Transaction]:
    if len(data) > MAX_BYTES:
        raise _fail("The file is larger than 2 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _fail("The file is not a UTF-8 text CSV.") from None
    if not text.strip():
        raise _fail("The file is empty.")

    reader = csv.DictReader(io.StringIO(text))
    headers = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        raise _fail(f"Missing columns: {', '.join(missing)}.")
    reader.fieldnames = headers

    rows: list[Transaction] = []
    for record in reader:
        if not any((v or "").strip() for k, v in record.items() if k is not None):
            continue
        if len(rows) >= MAX_ROWS:
            raise _fail("The file has more than 5,000 rows.")
        line = reader.line_num
        debit = _parse_amount(record.get("debit"), line)
        credit = _parse_amount(record.get("credit"), line)
        if debit == 0 and credit == 0:
            raise _fail(f"In row {line}, there is no debit or credit amount.")
        balance_text = (record.get("balance") or "").strip()
        rows.append(Transaction(
            date=_parse_date(record.get("date") or "", line),
            description=redact((record.get("description") or "").strip()),
            debit=debit,
            credit=credit,
            balance=_parse_amount(balance_text, line) if balance_text else None,
        ))
    if not rows:
        raise _fail("The file has no transactions.")
    return rows
