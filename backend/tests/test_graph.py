"""The goal agent graph (SRS section 7) end to end, with a fake Sarvam.

The fake is the real SarvamClient over httpx.MockTransport, so every HTTP request
body the app would send is captured and inspected.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from decimal import Decimal as D

import httpx
import pytest

import app.execution as exec_mod
import app.tools as tools_mod
from app.config import Settings
from app.runner import Choices, Runner
from app.redact import redact
from app.sarvam import SarvamClient

GOAL = {"title": "Buy a laptop", "goal_type": "purchase", "deadline": None,
        "language": "en-IN", "missing_facts": [], "price_text": "₹60,000", "saved_text": None}
RESEARCH = {**GOAL, "title": "Research renewable energy", "goal_type": "research", "price_text": None}


def t(id, tool, deps=(), args="{}"):
    return {"id": id, "title": f"Run {tool}", "tool": tool, "args": args,
            "depends_on": list(deps), "done_when": "its code check passes"}


GOOD_PLAN = {"can_do": ["analyse spending", "compare futures"], "cannot_do": [],
             "tasks": [t("t1", "analyze_spending"), t("t2", "compare_futures", ["t1"])]}
CIRCULAR = {**GOOD_PLAN, "tasks": [t("t1", "analyze_spending", ["t2"]), t("t2", "compare_futures", ["t1"])]}
UNKNOWN_TOOL = {**GOOD_PLAN, "tasks": [*GOOD_PLAN["tasks"], t("t3", "book_flight", ["t2"])]}
NO_TASKS = {"can_do": [], "cannot_do": ["web research"], "tasks": []}
SUMMARY = {"text": "If you change nothing, the laptop takes {change_nothing_time}. "
                   "With your cuts it takes {cut_spending_time}."}
CHOICES = Choices(cuts={"Food delivery": D("2500")}, unused=["CINEBOX", "GYMPASS"])


class FakeSarvam:
    """Scripted replies, chosen by the JSON schema name of each request."""

    def __init__(self, **script):
        self.script = {k: list(v) for k, v in script.items()}
        self.requests: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path != "/v2/chat/completions":  # /translate, /speech-to-text, /text-to-speech
            self.requests.append(f"{path} {request.content[:2000]!r}")
            item = self.script[path].pop(0)
            return httpx.Response(item, json={"error": {"message": "fake"}}) if isinstance(item, int) \
                else httpx.Response(200, json=item)
        body = json.loads(request.content)
        self.requests.append(json.dumps(body, ensure_ascii=False))
        name = body["response_format"]["json_schema"]["name"]
        item = self.script[name].pop(0)
        content = item if isinstance(item, str) else json.dumps(item)
        return httpx.Response(200, json={"choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]})

    def client(self) -> SarvamClient:
        async def no_sleep(_):
            return None
        return SarvamClient(Settings(sarvam_api_key="test-key"),
                            transport=httpx.MockTransport(self.handler), sleep=no_sleep)

    def names(self) -> list[str]:
        return [json.loads(r)["response_format"]["json_schema"]["name"] if r.startswith("{")
                else r.split(" ", 1)[0] for r in self.requests]


def run_goal(fake, text, statement, *, approve=True, choices=CHOICES, max_steps=25):
    async def go():
        async with fake.client() as llm:
            runner = Runner(llm, max_steps=max_steps)
            events = await runner.start(text, statement, choices)
            approval = runner.awaiting
            if approval is not None:
                events += await runner.resume(approve=approve)
            return runner, events, approval
    return asyncio.run(go())


def types(events):
    return [e["type"] for e in events]


@pytest.fixture
def calls(monkeypatch):
    """Count real tool runs."""
    counts: dict[str, int] = {}
    real = tools_mod.run_tool

    def counting(name, *a, **kw):
        counts[name] = counts.get(name, 0) + 1
        return real(name, *a, **kw)

    monkeypatch.setattr(exec_mod, "run_tool", counting)
    return counts


# ---------- happy path ----------

def test_laptop_goal_ends_with_verified_numbers(sample_bytes, expected, calls):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, events, approval = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    r = runner.result
    assert r["status"] == "done", r["message"]
    assert [task["status"] for task in r["tasks"].values()] == ["verified", "verified"]
    fut = r["outputs"]["t2:1"]["futures"]
    want = expected["futures"]
    assert fut["change_nothing"]["months"] == want["change_nothing"]["months"]
    assert fut["cut_spending"]["months"] == want["cut_spending"]["months"]
    assert D(fut["emi"]["emi"]).quantize(D("0.01")) == D(str(want["emi"]["emi"]))
    assert "takes 10 months" in r["message"] and "takes 7 months" in r["message"]
    assert "not financial advice" in r["message"]
    assert calls == {"analyze_spending": 1, "compare_futures": 1}
    assert fake.names() == ["GoalIntake", "PlannerReply", "SummaryReply"]
    order = types(events)
    for name in ["goal_understood", "plan_ready", "approval_needed", "task_started",
                 "check_passed", "task_verified", "run_finished"]:
        assert name in order
    assert order.index("approval_needed") < order.index("task_started")


def test_approval_shows_which_values_are_defaults(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    _, _, approval = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    values = {v["name"]: v for v in approval["values"]}
    assert values["price"]["source"] == "your words" and values["price"]["shown"] == "₹60,000"
    for name in ("already_saved", "annual_rate_percent", "tenure_months"):
        assert values[name]["source"] == "default"
    assert values["cuts"]["source"] == "you (command line)"


def test_nothing_runs_before_approval(sample_bytes, calls):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])

    async def go():
        async with fake.client() as llm:
            runner = Runner(llm)
            events = await runner.start("I want a ₹60,000 laptop", sample_bytes, CHOICES)
            return runner, events
    runner, events = asyncio.run(go())
    assert runner.awaiting is not None
    assert calls == {} and "task_started" not in types(events)


# ---------- privacy ----------

def test_no_transaction_description_in_any_llm_request(sample_bytes):
    extra = ("2026-09-10,ZXQ TRADERS 42,450,,\n2026-10-10,ZXQ TRADERS 42,450,,\n"
             "2026-11-10,ZXQ TRADERS 42,450,,\n"
             "2026-09-12,UPI/RAHUL SHARMA/rahul@okaxis/PAYMENT,500,,\n"
             "2026-10-12,UPI/RAHUL SHARMA/rahul@okaxis/PAYMENT,500,,\n")
    statement = sample_bytes.rstrip(b"\n") + b"\n" + extra.encode()
    descriptions = {row["description"] for row in csv.DictReader(io.StringIO(statement.decode()))}
    forbidden = descriptions | {redact(d) for d in descriptions}
    forbidden |= {"ZXQ", "TRADERS", "RAHUL", "SHARMA", "okaxis"}

    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, _, _ = run_goal(fake, "I want a ₹60,000 laptop", statement)
    assert runner.result["status"] == "done"
    assert len(fake.requests) == 3
    for body in fake.requests:
        for text in forbidden:
            assert text not in body, f"{text!r} reached the LLM"


# ---------- G4: invalid plans ----------

def test_circular_plan_is_fixed_once_then_runs(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[CIRCULAR, GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, _, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    assert runner.result["status"] == "done"
    assert fake.names().count("PlannerReply") == 2
    assert "circular" in fake.requests[2]  # the exact error goes back to the LLM


def fixed_after(bad, sample_bytes, calls):
    """Two rejected plans: code shows its fixed plan for approval; nothing runs (rejected here)."""
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[bad, bad])
    runner, events, approval = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes, approve=False)
    assert approval["made_by"].startswith("code: a fixed safe plan")
    assert [t["tool"] for t in approval["tasks"]] == ["analyze_spending", "compare_futures",
                                                      "create_reminders"]  # GOAL names no item
    assert runner.result["status"] == "cancelled" and calls == {}
    assert fake.names() == ["GoalIntake", "PlannerReply", "PlannerReply"]
    rejected = [e["data"] for e in events if e["type"] == "plan_rejected"]
    assert [r["attempt"] for r in rejected] == [1, 2]
    return fake, rejected


def test_circular_plan_twice_uses_the_fixed_plan(sample_bytes, calls):
    fake, rejected = fixed_after(CIRCULAR, sample_bytes, calls)
    assert all("circular" in " ".join(r["errors"]) for r in rejected)
    assert "circular" in fake.requests[2]  # the exact reason went back in the retry


def test_unknown_tool_twice_uses_the_fixed_plan(sample_bytes, calls):
    _, rejected = fixed_after(UNKNOWN_TOOL, sample_bytes, calls)
    assert "book_flight" in rejected[0]["errors"][0]


def test_made_up_amount_twice_uses_the_fixed_plan(sample_bytes, calls):
    bad = {**GOOD_PLAN, "tasks": [t("t1", "analyze_spending"),
                                  t("t2", "compare_futures", ["t1"], '{"already_saved": "5000"}')]}
    _, rejected = fixed_after(bad, sample_bytes, calls)
    assert "already_saved" in rejected[0]["errors"][0]


def test_one_task_plan_twice_uses_the_fixed_plan(sample_bytes, calls):
    one = {**GOOD_PLAN, "tasks": [t("t1", "analyze_spending")]}
    fake, rejected = fixed_after(one, sample_bytes, calls)
    assert rejected[0]["errors"] == ["A plan needs 2 to 7 tasks; this one has 1."]
    assert "A plan needs 2 to 7 tasks; this one has 1." in fake.requests[2]


def test_an_empty_plan_for_a_purchase_is_retried_with_the_reason(sample_bytes):
    """Live, sarvam-105b returned no tasks for this goal on the first try in 7 of 20 runs."""
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[NO_TASKS, GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, _, approval = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    assert runner.result["status"] == "done" and approval["made_by"] == "the model, checked by code"
    assert "The plan has no tasks, but this goal can use these tools: analyze_spending, " \
           "compare_futures, create_reminders." in fake.requests[2]


def test_no_fixed_plan_when_too_little_is_possible(sample_bytes, calls):
    """A research goal with no price: only analyze_spending fits, so the run stops clearly."""
    one = {**GOOD_PLAN, "tasks": [t("t1", "analyze_spending")]}
    fake = FakeSarvam(GoalIntake=[RESEARCH], PlannerReply=[one, one])
    runner, _, approval = run_goal(fake, "Research renewable energy", sample_bytes)
    assert approval is None and runner.result["status"] == "plan_failed" and calls == {}


# ---------- approval ----------

def test_rejected_plan_runs_nothing_and_calls_no_llm(sample_bytes, calls):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN])
    runner, events, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes, approve=False)
    assert runner.result["status"] == "cancelled"
    assert "rejected" in runner.result["message"]
    assert calls == {} and "SummaryReply" not in fake.names()
    assert all(task["status"] == "pending" for task in runner.result["tasks"].values())


# ---------- G9: a failed check ----------

def test_failed_check_never_marks_verified(sample_bytes, monkeypatch):
    real = tools_mod.analyze_spending

    def wrong(txs):
        s = real(txs)
        return s.model_copy(update={"total_debits": s.total_debits + 1})

    monkeypatch.setattr(tools_mod, "analyze_spending", wrong)
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN])
    runner, events, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    r = runner.result
    assert r["tasks"]["t1"]["status"] == "failed"
    assert r["tasks"]["t2"]["status"] == "skipped"
    assert r["status"] == "failed" and "SummaryReply" not in fake.names()
    assert "check_failed" in types(events) and "task_verified" not in types(events)
    assert r["tasks"]["t1"]["evidence"] and not all(e["passed"] for e in r["tasks"]["t1"]["evidence"])


def test_unknown_unused_subscription_fails_the_task(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN])
    choices = Choices(cuts={}, unused=["NETFLIX"])
    runner, _, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes, choices=choices)
    assert runner.result["tasks"]["t2"]["status"] == "failed"
    assert "NETFLIX" in runner.result["tasks"]["t2"]["error"]


# ---------- summary placeholders ----------

@pytest.mark.parametrize("text", ["It takes 9 months.", "It takes {months_to_mars}.", "Takes ९ months."])
def test_bad_summary_falls_back_to_the_template(sample_bytes, text):
    """Rejected twice (the reason is sent back once), so code's template is used."""
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN],
                      SummaryReply=[{"text": text}, {"text": text}])
    runner, events, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    msg = runner.result["message"]
    assert runner.result["status"] == "done"
    assert "9 months" not in msg and "९" not in msg and "months_to_mars" not in msg
    assert "10 months" in msg  # the template, filled by code
    assert "recovery_chosen" in types(events)
    assert types(events).count("summary_rejected") == 2
    assert fake.names().count("SummaryReply") == 2


def test_a_rejected_summary_is_fixed_on_retry(sample_bytes):
    bad = {"text": "Your biggest costs are {top_expenses} and {subscriptions_found}."}
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[bad, SUMMARY])
    runner, events, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    rejected = [e for e in events if e["type"] == "summary_rejected"]
    assert [(e["data"]["attempt"], e["data"]["text"], e["data"]["reason"]) for e in rejected] == [
        (1, bad["text"], "the summary put other names in the list of top expenses")]
    assert not any(e["type"] == "recovery_chosen" for e in events)
    assert runner.result["message"].startswith("If you change nothing, the laptop takes 10 months")


# ---------- G5 and unclear amounts ----------

def test_unsupported_goal_says_so_honestly(sample_bytes, calls):
    fake = FakeSarvam(GoalIntake=[RESEARCH], PlannerReply=[NO_TASKS])
    runner, _, approval = run_goal(fake, "Research renewable energy and write a report", sample_bytes)
    assert approval is None and calls == {}
    assert runner.result["status"] == "unsupported"
    assert "can't" in runner.result["message"] and "compare" in runner.result["message"]
    assert fake.names() == ["GoalIntake", "PlannerReply"]


def test_goal_without_statement_is_unsupported_without_planning():
    fake = FakeSarvam(GoalIntake=[GOAL])
    runner, _, approval = run_goal(fake, "I want a ₹60,000 laptop", None)
    assert approval is None and runner.result["status"] == "unsupported"
    assert "statement" in runner.result["message"]
    assert fake.names() == ["GoalIntake"]


@pytest.mark.parametrize("text", ["I want a laptop", "a laptop for 60k or 80k"])
def test_unclear_price_stops_and_asks(sample_bytes, text):
    fake = FakeSarvam(GoalIntake=[{**GOAL, "price_text": None}])
    runner, _, approval = run_goal(fake, text, sample_bytes)
    assert approval is None and runner.result["status"] == "needs_input"
    assert "price" in runner.result["message"].lower()
    assert fake.names() == ["GoalIntake"]


# ---------- bounded loops ----------

def test_step_limit_stops_cleanly(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, events, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes, max_steps=5)
    assert runner.result["status"] == "step_limit"
    assert "5-step limit" in runner.result["message"]
    assert types(events)[-1] == "run_finished"


# ---------- the LLM points to the price; code reads it ----------

def test_llm_pointer_to_a_bare_price_is_read_by_code(sample_bytes):
    goal = {**GOAL, "price_text": "60000"}
    fake = FakeSarvam(GoalIntake=[goal], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, _, approval = run_goal(fake, "I want a 60000 laptop", sample_bytes)
    assert runner.result["status"] == "done"
    assert {v["name"]: v["shown"] for v in approval["values"]}["price"] == "₹60,000"


@pytest.mark.parametrize("price_text", ["₹55,000", "about sixty thousand"])
def test_llm_pointer_not_in_the_users_words_asks(sample_bytes, price_text, calls):
    fake = FakeSarvam(GoalIntake=[{**GOAL, "price_text": price_text}])
    runner, _, approval = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    assert approval is None and runner.result["status"] == "needs_input"
    assert fake.names() == ["GoalIntake"] and calls == {}


def test_intake_asks_the_llm_for_price_and_saved_text(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    schema = json.loads(fake.requests[0])["response_format"]["json_schema"]["schema"]
    assert {"price_text", "saved_text"} <= set(schema["properties"])
