"""The summary: one retry with code's exact reason, then the template (like the planner)."""

from __future__ import annotations

import json

from resolute.narrate import template
from resolute.summary import FIRST, RETRY, TEMPLATE, write_summary
from tests.test_graph import FakeSarvam

VALUES = {"monthly_surplus": "₹6,000", "change_nothing_time": "10 months",
          "top_expenses": "Rent (₹10,000), Groceries (₹4,200) and Food delivery (₹4,000)",
          "subscriptions_found": "CINEBOX, GYMPASS"}
TEMPLATE_VALUES = {k: f"<{k}>" for k in (
    "monthly_income", "monthly_spend", "price", "remaining", "change_nothing_monthly",
    "cut_total", "cut_spending_monthly", "cut_spending_time", "emi_rate", "emi_tenure",
    "emi_monthly", "emi_total_paid", "emi_extra_interest", "emi_fits")} | VALUES
GOOD = {"text": "You keep {monthly_surplus} a month. Changing nothing takes {change_nothing_time}."}
MIXED = {"text": "Your biggest costs are {top_expenses} and {subscriptions_found}."}
DIGIT = {"text": "It takes 10 months."}


def run(*replies):
    import asyncio

    fake = FakeSarvam(SummaryReply=list(replies))

    async def go():
        async with fake.client() as llm:
            return await write_summary(llm, TEMPLATE_VALUES, "en-IN")
    return asyncio.run(go()), fake


def test_a_good_summary_passes_first_time():
    result, fake = run(GOOD)
    assert result.outcome == FIRST and result.rejected == []
    assert result.text == "You keep ₹6,000 a month. Changing nothing takes 10 months."
    assert len(fake.requests) == 1


def test_a_rejected_summary_gets_the_exact_reason_back_once():
    result, fake = run(MIXED, GOOD)
    assert result.outcome == RETRY
    assert result.rejected == [{"attempt": 1, "text": MIXED["text"],
                                "reason": "the summary put other names in the list of top expenses"}]
    second = json.loads(fake.requests[1])["messages"]
    assert second[-2] == {"role": "assistant", "content": json.dumps(MIXED, separators=(",", ":"))}
    assert second[-1]["role"] == "user"
    assert "the summary put other names in the list of top expenses" in second[-1]["content"]
    assert result.text.startswith("You keep ₹6,000")


def test_two_rejections_use_the_template_and_no_third_call():
    result, fake = run(MIXED, DIGIT)
    assert result.outcome == TEMPLATE
    assert [r["reason"] for r in result.rejected] == [
        "the summary put other names in the list of top expenses",
        "the summary typed a number itself instead of using a placeholder"]
    assert result.text == template(TEMPLATE_VALUES)
    assert len(fake.requests) == 2
