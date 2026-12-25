"""Amounts come from the user's words or from code defaults, never from the LLM."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.amounts import DEFAULT_RATE, DEFAULT_SAVED, DEFAULT_TENURE, extract_facts, parse_money


@pytest.mark.parametrize(
    "text, target",
    [
        ("I want a ₹60,000 laptop", "60000"),
        ("I want a 60k laptop", "60000"),
        ("I want a 60K laptop", "60000"),
        ("laptop for 60 thousand", "60000"),
        ("a bike for 1.2 lakh", "120000"),
        ("a bike for 1.2 lakhs", "120000"),
        ("a bike for ₹1,20,000", "120000"),
        ("phone worth Rs. 25000", "25000"),
        ("phone worth 25,000 rupees", "25000"),
        ("a ₹६०,००० laptop", "60000"),
        ("a flat for 1 crore", "10000000"),
        ("I want a 60000 laptop", "60000"),
        ("I have to buy a 60k laptop", "60000"),
    ],
)
def test_target_amount_from_words(text, target):
    facts = extract_facts(text)
    assert facts.problem is None, facts.problem
    assert facts.target == D(target)


def test_defaults_when_not_said():
    facts = extract_facts("I want a ₹60,000 laptop")
    assert facts.already_saved == DEFAULT_SAVED == D("0")
    assert facts.annual_rate_percent == DEFAULT_RATE == D("16")
    assert facts.tenure_months == DEFAULT_TENURE == 12
    assert facts.defaults == ["already_saved", "annual_rate_percent", "tenure_months"]


def test_values_from_the_users_words():
    facts = extract_facts("I want a ₹60,000 laptop. I have saved 10k. EMI at 14% for 9 months")
    assert (facts.target, facts.already_saved) == (D("60000"), D("10000"))
    assert (facts.annual_rate_percent, facts.tenure_months) == (D("14"), 9)
    assert facts.defaults == []


def test_emi_years_become_months():
    assert extract_facts("₹60,000 laptop on a loan for 2 years").tenure_months == 24


def test_months_without_emi_are_a_deadline_not_a_tenure():
    facts = extract_facts("Save for a ₹60,000 laptop in 10 months")
    assert facts.tenure_months == 12 and "tenure_months" in facts.defaults


@pytest.mark.parametrize(
    "text",
    [
        "I want a laptop",
        "I want a laptop for 60",            # too small to be a price, no currency
        "a laptop for 60k or 80k",           # two prices
        "a laptop by December 2027",         # a year is not a price
        "₹60,000 laptop at 12% or 14% EMI",  # two rates
    ],
)
def test_unclear_amounts_stop_and_ask(text):
    facts = extract_facts(text)
    assert facts.problem
    assert "?" in facts.problem or "Please" in facts.problem


def test_unclear_price_is_never_guessed():
    facts = extract_facts("a laptop for 60k or 80k")
    assert facts.target is None


@pytest.mark.parametrize(
    "text, values",
    [
        ("₹1,20,000 and 60k", ["120000", "60000"]),
        ("16% for 12 months", []),
        ("in 2027", []),
    ],
)
def test_parse_money(text, values):
    assert [str(m.value) for m in parse_money(text)] == values
