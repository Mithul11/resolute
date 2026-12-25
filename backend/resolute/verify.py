"""Code checks that decide "verified" (SRS section 6, G9, CLAUDE.md rule 2).

Each check uses a different method from finance.py, so a wrong formula there is
caught here instead of being repeated:
- analyze_spending: add up debits and credits and count rows straight from the
  transactions, then compare with the summary.
- compare_futures: simulate month by month. Savings reach the goal in month N
  and not in month N-1; the EMI balance ends at 0 within 1 paisa; the interest
  added each month sums to extra_interest.
"""

from __future__ import annotations

import csv
import io
from decimal import Decimal

from pydantic import BaseModel

from resolute.finance import Futures, FuturesInput, SpendingSummary
from resolute.statement import Transaction

PAISA = Decimal("0.01")
ZERO = Decimal("0")
MAX_SIMULATED_MONTHS = 10_000


class CheckResult(BaseModel):
    name: str
    passed: bool
    detail: str


def _check(name: str, ok: bool, detail: str) -> CheckResult:
    return CheckResult(name=name, passed=bool(ok), detail=detail)


def count_data_rows(data: bytes) -> int:
    """Rows after the header that have any non-blank cell."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    return sum(1 for row in rows[1:] if any(cell.strip() for cell in row))


# ---------- analyze_spending ----------

def check_analyze_spending(txs: list[Transaction], file_row_count: int,
                           summary: SpendingSummary) -> list[CheckResult]:
    full = set(summary.full_months)
    debits = credits = ZERO
    for tx in txs:
        if f"{tx.date.year:04d}-{tx.date.month:02d}" in full:
            debits += tx.debit
            credits += tx.credit
    n = Decimal(len(full)) if full else Decimal(1)
    category_sum = sum(summary.category_totals.values(), ZERO)
    return [
        _check("row_count", len(txs) == file_row_count == summary.row_count,
               f"file rows {file_row_count}, read {len(txs)}, summary {summary.row_count}"),
        _check("total_debits", debits == summary.total_debits,
               f"debits added directly {debits}, summary {summary.total_debits}"),
        _check("category_totals", category_sum == debits,
               f"categories add up to {category_sum}, debits added directly {debits}"),
        _check("monthly_figures",
               summary.monthly_income == credits / n and summary.monthly_spend == debits / n
               and summary.monthly_surplus == credits / n - debits / n,
               f"income {credits / n}, spend {debits / n} over {len(full)} full months"),
    ]


# ---------- compare_futures ----------

def _months_ok(remaining: Decimal, monthly: Decimal, months: int | None) -> tuple[bool, str]:
    """Save `monthly` each month: reached in month N and not in month N-1."""
    if remaining <= 0:
        return months == 0, f"nothing left to save; got {months}"
    if monthly <= 0:
        return months is None, f"saving {monthly} a month never reaches it; got {months}"
    if months is None or months < 1:
        return False, f"saving {monthly} a month does reach {remaining}; got {months}"
    if months > MAX_SIMULATED_MONTHS:
        return False, f"{months} months is beyond the simulated range"
    saved = ZERO
    before = ZERO
    for _ in range(months):
        before = saved
        saved += monthly
    ok = before < remaining <= saved
    return ok, f"after {months - 1} months {before}, after {months} months {saved}, need {remaining}"


def _subscriptions_total(inp: FuturesInput) -> Decimal:
    seen: dict[str, Decimal] = {}
    for r in inp.unused_subscriptions:
        seen.setdefault(r.merchant, r.amount)
    total = ZERO
    for amount in seen.values():
        total += amount
    return total


def check_compare_futures(inp: FuturesInput, out: Futures) -> list[CheckResult]:
    remaining = inp.price - inp.already_saved if inp.price > inp.already_saved else ZERO
    total_cut = _subscriptions_total(inp)
    for amount in inp.cuts.values():
        total_cut += amount
    cut_monthly = inp.monthly_surplus + total_cut

    nothing_ok, nothing_detail = _months_ok(remaining, inp.monthly_surplus, out.change_nothing.months)
    cut_ok, cut_detail = _months_ok(remaining, cut_monthly, out.cut_spending.months)

    e = out.emi
    r = inp.annual_rate_percent / Decimal(1200)
    balance, interest_sum = e.principal, ZERO
    for _ in range(inp.tenure_months):
        interest = balance * r
        interest_sum += interest
        balance = balance + interest - e.emi
    fits = inp.monthly_surplus > 0 and e.emi <= inp.monthly_surplus

    return [
        _check("remaining", out.remaining == remaining and e.principal == remaining,
               f"price {inp.price} - saved {inp.already_saved} = {remaining}; got {out.remaining}"),
        _check("change_nothing_monthly", out.change_nothing.monthly == inp.monthly_surplus,
               f"surplus {inp.monthly_surplus}; got {out.change_nothing.monthly}"),
        _check("change_nothing_months", nothing_ok, nothing_detail),
        _check("cut_spending_monthly",
               out.cut_spending.total_cut == total_cut and out.cut_spending.monthly == cut_monthly,
               f"cut {total_cut}, monthly {cut_monthly}; got {out.cut_spending.total_cut}, "
               f"{out.cut_spending.monthly}"),
        _check("cut_spending_months", cut_ok, cut_detail),
        _check("emi_terms", e.annual_rate_percent == inp.annual_rate_percent
               and e.tenure_months == inp.tenure_months,
               f"rate {e.annual_rate_percent}, months {e.tenure_months}"),
        _check("emi_balance", abs(balance) <= PAISA,
               f"balance after {inp.tenure_months} payments of {e.emi}: {balance}"),
        _check("emi_interest", abs(interest_sum - e.extra_interest) <= PAISA,
               f"interest added month by month {interest_sum}; extra_interest {e.extra_interest}"),
        _check("emi_total_paid", abs(e.total_paid - e.emi * inp.tenure_months) <= PAISA,
               f"total paid {e.total_paid}"),
        _check("emi_fits", e.fits_in_surplus == fits, f"fits {fits}; got {e.fits_in_surplus}"),
    ]
