"""The LLM writes placeholders; code fills in every number."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.narrate import fill, format_inr, template

VALUES = {"change_nothing_time": "10 months", "monthly_surplus": "₹6,000"}


def test_fill_replaces_placeholders():
    text, problem = fill("You save {monthly_surplus} a month; it takes {change_nothing_time}.", VALUES)
    assert problem is None
    assert text == "You save ₹6,000 a month; it takes 10 months."


def test_unknown_placeholder_is_rejected():
    text, problem = fill("It takes {months_to_mars}.", VALUES)
    assert text is None and "months_to_mars" in problem


@pytest.mark.parametrize("bad", ["It takes 9 months.", "It takes {change_nothing_time}, about ९ months.",
                                 "You save ₹6,000 a month."])
def test_any_typed_digit_is_rejected(bad):
    text, problem = fill(bad, VALUES)
    assert text is None and "number" in problem


@pytest.mark.parametrize("bad", ["It takes {change_nothing_time.", "{}", "{Monthly_Surplus}", ""])
def test_malformed_or_empty_text_is_rejected(bad):
    assert fill(bad, VALUES)[0] is None


@pytest.mark.parametrize(
    "amount, shown",
    [("120000", "₹1,20,000"), ("5443.8512", "₹5,443.85"), ("6000", "₹6,000"),
     ("999", "₹999"), ("10000000", "₹1,00,00,000"), ("-500", "-₹500")],
)
def test_format_inr(amount, shown):
    assert format_inr(D(amount)) == shown


def test_template_needs_only_known_values():
    keys = {
        "monthly_income", "monthly_spend", "monthly_surplus", "price", "already_saved", "remaining",
        "top_category", "top_category_amount", "subscriptions", "change_nothing_monthly",
        "change_nothing_time", "cut_spending_monthly", "cut_spending_time", "cut_total",
        "emi_monthly", "emi_tenure", "emi_rate", "emi_extra_interest", "emi_total_paid", "emi_fits",
    }
    text = template({k: f"<{k}>" for k in keys})
    assert "{" not in text and "<change_nothing_time>" in text
