"""The LLM writes placeholders; code fills in every number."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from app.narrate import (
    PLACEHOLDER,
    TEMPLATE,
    fill,
    format_inr,
    template,
    top_expenses,
    waiting_lines,
)

TEMPLATE_KEYS = set(PLACEHOLDER.findall(TEMPLATE))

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
        "top_expenses", "subscriptions_found", "change_nothing_monthly",
        "change_nothing_time", "cut_spending_monthly", "cut_spending_time", "cut_total",
        "emi_monthly", "emi_tenure", "emi_rate", "emi_extra_interest", "emi_total_paid", "emi_fits",
    }
    assert TEMPLATE_KEYS <= keys
    text = template({k: f"<{k}>" for k in keys})
    assert "{" not in text and "<change_nothing_time>" in text


# ---------- code ranks the expenses; the LLM only words them ----------

ANALYSIS = {"top_categories": [["Shopping", "3000"], ["Rent", "10000"], ["Subscriptions", "798"],
                               ["Food delivery", "6000"], ["Fuel", "0"]],
            "recurring_subscriptions": [{"merchant": "GYMPASS"}, {"merchant": "CINEBOX"}]}


def test_code_picks_the_top_three_expenses_in_order():
    assert top_expenses(ANALYSIS) == [("Rent", D("10000")), ("Food delivery", D("6000")),
                                      ("Shopping", D("3000"))]


def values():
    v = {"top_expenses": "Rent (₹10,000), Food delivery (₹6,000) and Shopping (₹3,000)",
         "subscriptions_found": "CINEBOX, GYMPASS", "monthly_income": "₹32,000"}
    return v


@pytest.mark.parametrize("text", [
    # the real sarvam-105b sentence from the live run, with the placeholders it used then
    "Your largest expense is {top_category} at {top_category_amount}, followed by {subscriptions}.",
    # the same mistake with today's placeholders
    "Your largest expense is {top_expenses}, followed by {subscriptions_found}.",
    "Your biggest costs are {subscriptions_found}.",
    "Most of your money goes to Rent.",
    # live run 3 (25 Dec 2026): no ranking word, but subscriptions tacked onto the top three
    "Your current {monthly_income} leaves you with a surplus after covering your {top_expenses} "
    "and {subscriptions_found}.",
])
def test_the_llm_cannot_rank_expenses(text):
    filled, problem = fill(text, values())
    assert filled is None and problem


def test_wording_the_code_ranking_is_allowed():
    filled, problem = fill("Your biggest monthly expenses are {top_expenses}. "
                           "You also pay for {subscriptions_found}.", values())
    assert problem is None
    assert filled.startswith("Your biggest monthly expenses are Rent (₹10,000), Food delivery")


def test_the_template_lists_the_top_three_in_code_order():
    text = template({k: k for k in TEMPLATE_KEYS} | values())
    assert "Your biggest monthly expenses are Rent (₹10,000), Food delivery (₹6,000) and " \
           "Shopping (₹3,000)." in text


# ---------- Cost of waiting wording ----------

def _waiting(avoidable):
    def option(d, later, amount):
        return {"delay_months": d, "start_now_finish": "2027-07-01", "start_later_finish": later,
                "monthly_cut": None if amount is None else "3000",
                "avoidable_spending": amount, "assumption": "Assumes nothing is saved while you wait."}
    return {"first": "2027-01-01", "options": [
        option(1, "2027-08-01", avoidable and "3000"),
        option(3, "2027-10-01", avoidable and "9000"),
        option(6, "2028-01-01", avoidable and "18000")]}


def test_waiting_lines_with_cuts():
    text = "\n".join(waiting_lines(_waiting(True)))
    assert "Assumes nothing is saved while you wait." in text
    assert "Start now:          goal reached in July 2027" in text
    assert ("Start in 3 months:  goal reached in October 2027, with ₹9,000 of avoidable "
            "spending in the meantime") in text
    assert "Start in 1 month:   goal reached in August 2027" in text
    assert "January 2028" in text and "₹18,000" in text


def test_waiting_lines_with_no_cuts_show_only_the_finish_month():
    text = "\n".join(waiting_lines(_waiting(None)))
    assert "goal reached in October 2027\n" in text
    assert "₹" not in text and "avoidable" not in text


def test_waiting_lines_are_empty_when_not_shown():
    assert waiting_lines(None) == []


@pytest.mark.parametrize("avoidable", [True, None])
def test_waiting_lines_never_shame(avoidable):
    text = "\n".join(waiting_lines(_waiting(avoidable))).lower()
    for word in ("waste", "should", "lose", "lost", "fail", "bad", "mistake", "only", "!"):
        assert word not in text


# ---------- harmless phrases are not rankings ----------

FUTURES_VALUES = values() | {"cut_spending_time": "7 months", "change_nothing_time": "10 months",
                             "emi_tenure": "12 months"}


@pytest.mark.parametrize("text", [
    "With your cuts you reach the goal in at most {cut_spending_time}.",
    "The EMI runs for at the most {emi_tenure}.",
    "The second option, cutting spending, takes {cut_spending_time}.",
    "The third way is to buy now on EMI over {emi_tenure}.",
    "You could top up your savings to finish sooner than {change_nothing_time}.",
])
def test_harmless_phrases_are_not_rankings(text):
    filled, problem = fill(text, FUTURES_VALUES)
    assert problem is None, problem
    assert "{" not in filled


@pytest.mark.parametrize("text", [
    "Most of your money goes to Rent.",
    "Your biggest costs are {subscriptions_found}.",
    "At most, Rent is your largest expense.",           # a harmless phrase can't hide a ranking
    "The second biggest expense is {subscriptions_found}.",
    "Your top spending is on food delivery.",
    "Rent is followed by {subscriptions_found}.",
])
def test_rankings_are_still_rejected(text):
    filled, problem = fill(text, FUTURES_VALUES)
    assert filled is None and "ranked" in problem


def test_typed_digits_stay_rejected_even_in_a_harmless_phrase():
    filled, problem = fill("You reach it in at most 12 months.", FUTURES_VALUES)
    assert filled is None and "number" in problem


@pytest.mark.parametrize("text", [
    "The user earns {monthly_income} a month.",
    "They keep {monthly_surplus} each month.",
    "You earn {monthly_income}, and it fits within their surplus.",
])
def test_a_summary_must_speak_to_the_person(text):
    done, reason = fill(text, {"monthly_income": "₹1", "monthly_surplus": "₹1"})
    assert done is None and "you" in reason
