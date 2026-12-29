"""Finds the table inside a bank's CSV: its encoding, separator, header row and columns.

Banks name their columns differently, put account details above the table and add opening
balances and totals to it. This module only finds which cell is which; statement.py reads
the values. Messages never repeat a cell from the file.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

HEADER_WITHIN = 60  # account details above the table are never longer than this
FILLER = frozenset({"inr", "rs", "rupees", "amt", "amount", "in"})
ALIASES: dict[str, tuple[str, ...]] = {  # best name first
    "date": ("date", "transaction date", "txn date", "tran date", "trans date", "posting date", "post date",
             "value date", "value dt"),
    "description": ("description", "narration", "particulars", "transaction remarks", "remarks",
                    "transaction description", "transaction details", "transaction particulars", "details"),
    "debit": ("debit", "withdrawal", "withdrawals", "dr", "paid out", "money out", "debits"),
    "credit": ("credit", "deposit", "deposits", "cr", "paid", "money", "credits"),
    "balance": ("balance", "closing balance", "running balance", "available balance", "bal"),
    "amount": ("amount", "transaction"),
    "direction": ("dr cr", "cr dr", "debit credit", "credit debit", "type", "transaction type", "txn type"),
}
SUMMARY = re.compile(r"\b(opening|closing|balance|b/f|c/f|brought|carried|total|totals|summary)\b", re.IGNORECASE)


class FormatError(ValueError):
    """The table can't be found. The message is safe to show."""


@dataclass
class Table:
    columns: dict[str, int]  # field name -> column number
    rows: list[tuple[int, list[str]]]  # line number in the file, cells

    @property
    def signed(self) -> bool:
        """One amount column where money out is written with a minus sign."""
        return any(self.cell(r, "amount").lstrip("₹ ").startswith("-") for _, r in self.rows)

    def cell(self, row: list[str], name: str) -> str:
        at = self.columns.get(name)
        return row[at].strip() if at is not None and at < len(row) else ""

    def is_note(self, row: list[str]) -> bool:
        """A row that isn't a transaction: an opening balance, a total, or a line of text."""
        names = ("debit", "credit", "amount")
        paid = any(re.search(r"[1-9]", self.cell(row, n)) for n in names)
        written = any(re.search(r"[A-Za-z0-9]", self.cell(row, n)) for n in names)
        summary = bool(SUMMARY.search(self.cell(row, "description") or " ".join(row)))
        if not self.cell(row, "date"):
            return summary or not written
        return not paid and (summary or (not written and bool(self.cell(row, "balance"))))


def decode(data: bytes) -> str:
    if data[:4] == b"PK\x03\x04" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise FormatError("This is an Excel file. Open it and save it as CSV first.")
    if data[:4] == b"%PDF":
        raise FormatError("This is a PDF. Download the statement as CSV instead.")
    encodings = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise FormatError("The file is not a text CSV.")


def _name(cell: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", cell.lower()).split()
    return " ".join(w for w in words if w not in FILLER) or ("amount" if words else "")


def _columns(cells: list[str]) -> dict[str, int]:
    names = [_name(c) for c in cells]
    found = {}
    for field, aliases in ALIASES.items():
        at = next((names.index(a) for a in aliases if a in names), None)
        if at is not None and at not in found.values():
            found[field] = at
    return found


def _missing(columns: dict[str, int]) -> list[str]:
    need = [f for f in ("date", "description") if f not in columns]
    if "amount" in columns and "debit" not in columns and "credit" not in columns:
        return need
    return need + [f for f in ("debit", "credit") if f not in columns]


def find_table(data: bytes) -> Table:
    text = decode(data)
    if not text.strip():
        raise FormatError("The file is empty.")
    closest: list[str] | None = None
    for separator in (",", ";", "\t", "|"):
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
        try:
            lines = [(reader.line_num, row) for row in reader]
        except csv.Error:
            continue
        for n, (_, row) in enumerate(lines[:HEADER_WITHIN]):
            columns = _columns(row)
            missing = _missing(columns)
            if not missing:
                if "debit" in columns and "credit" in columns:
                    columns.pop("amount", None)
                    columns.pop("direction", None)
                return Table(columns, [(at, r) for at, r in lines[n + 1:] if any(c.strip() for c in r)])
            if columns and (closest is None or len(missing) < len(closest)):
                closest = missing
    raise FormatError(f"Missing columns: {', '.join(closest or ['date', 'description', 'debit', 'credit'])}.")
