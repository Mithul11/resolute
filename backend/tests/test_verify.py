"""verify.py checks (SRS section 6, G9). They use a different method from finance.py,
so a wrong formula in finance.py is caught rather than repeated."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.finance import FuturesInput, analyze_spending, compare_futures
from resolute.statement import read_statement
from resolute.verify import check_analyze_spending, check_compare_futures, count_data_rows


def passed(results) -> bool:
    return all(r.passed for r in results)


def failed_names(results) -> list[str]:
    return [r.name for r in results if not r.passed]


@pytest.fixture
def txs(sample_bytes):
    return read_statement(sample_bytes)


@pytest.fixture
def summary(txs):
    return analyze_spending(txs)


@pytest.fixture
def fin(summary):
    return FuturesInput(
        monthly_surplus=summary.monthly_surplus,
        monthly_by_category=summary.monthly_by_category,
        price=D("60000"),
        cuts={"Food delivery": D("2500")},
        unused_subscriptions=summary.recurring_subscriptions,
    )


# ---------- analyze_spending ----------

def test_count_data_rows_ignores_header_and_blank_lines():
    assert count_data_rows(b"date,description,debit,credit\n2026-01-01,A,1,\n\n2026-01-02,B,2,\n") == 2


def test_analyze_check_passes_on_the_sample(sample_bytes, txs, summary):
    results = check_analyze_spending(txs, count_data_rows(sample_bytes), summary)
    assert passed(results), [r.detail for r in results]


def test_analyze_check_fails_when_row_count_differs(sample_bytes, txs, summary):
    results = check_analyze_spending(txs, count_data_rows(sample_bytes) + 1, summary)
    assert "row_count" in failed_names(results)


def test_analyze_check_fails_when_debits_are_wrong(sample_bytes, txs, summary):
    bad = summary.model_copy(update={"total_debits": summary.total_debits + 1})
    assert not passed(check_analyze_spending(txs, count_data_rows(sample_bytes), bad))


def test_analyze_check_fails_when_a_category_is_lost(sample_bytes, txs, summary):
    totals = dict(summary.category_totals)
    totals.pop("Rent")
    bad = summary.model_copy(update={"category_totals": totals})
    assert "category_totals" in failed_names(check_analyze_spending(txs, count_data_rows(sample_bytes), bad))


def test_analyze_check_fails_when_income_is_wrong(sample_bytes, txs, summary):
    bad = summary.model_copy(update={"monthly_income": summary.monthly_income + 1})
    assert not passed(check_analyze_spending(txs, count_data_rows(sample_bytes), bad))


# ---------- compare_futures ----------

def test_futures_check_passes_on_the_sample(fin):
    results = check_compare_futures(fin, compare_futures(fin))
    assert passed(results), [r.detail for r in results]


def test_futures_check_passes_at_zero_interest(fin):
    inp = fin.model_copy(update={"annual_rate_percent": D("0")})
    assert passed(check_compare_futures(inp, compare_futures(inp)))


def test_futures_check_passes_when_unreachable(fin):
    inp = fin.model_copy(update={"monthly_surplus": D("0"), "cuts": {}, "unused_subscriptions": []})
    out = compare_futures(inp)
    assert out.change_nothing.months is None
    assert passed(check_compare_futures(inp, out))


@pytest.mark.parametrize("months", [9, 11])
def test_futures_check_catches_months_off_by_one(fin, months):
    out = compare_futures(fin)
    out.change_nothing.months = months
    assert "change_nothing_months" in failed_names(check_compare_futures(fin, out))


def test_futures_check_catches_reachable_marked_unreachable(fin):
    out = compare_futures(fin)
    out.cut_spending.months = None
    assert not passed(check_compare_futures(fin, out))


def test_futures_check_catches_a_simple_interest_emi_formula(fin):
    """A deliberately wrong formula: simple interest spread over the tenure."""
    out = compare_futures(fin)
    p, n = out.emi.principal, out.emi.tenure_months
    r = fin.annual_rate_percent / 1200
    wrong = p * (1 + r * n) / n
    out.emi.emi = wrong
    out.emi.total_paid = wrong * n
    out.emi.extra_interest = wrong * n - p  # consistent with itself, but wrong
    assert "emi_balance" in failed_names(check_compare_futures(fin, out))


def test_futures_check_catches_wrong_extra_interest(fin):
    out = compare_futures(fin)
    out.emi.extra_interest += D("1")
    assert "emi_interest" in failed_names(check_compare_futures(fin, out))


def test_futures_check_catches_a_wrong_cut_total(fin):
    out = compare_futures(fin)
    out.cut_spending.monthly += D("100")
    assert not passed(check_compare_futures(fin, out))


def test_futures_check_catches_wrong_fits_flag(fin):
    out = compare_futures(fin)
    out.emi.fits_in_surplus = not out.emi.fits_in_surplus
    assert not passed(check_compare_futures(fin, out))
