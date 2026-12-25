"""Recovery (SRS section 8), saved runs (G11) and acceptance tests A4 and A6.

SQLite file + InMemorySaver stand in for Postgres: a new Store on the same file
and a new Runner on the same saver behave like a restarted program. The real
Postgres version of A6 is in test_postgres.py and needs TEST_DATABASE_URL.
"""

from __future__ import annotations

import asyncio

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from test_graph import CHOICES, CIRCULAR, GOAL, GOOD_PLAN, SUMMARY, UNKNOWN_TOOL, FakeSarvam

import resolute.execution as exec_mod
import resolute.tools as tools_mod
from resolute.db import Store
from resolute.runner import Runner, resume_unfinished
from resolute.tools import FatalToolError, ToolError, TransientToolError, error_for_status

TEXT = "I want a ₹60,000 laptop"


class SimulatedCrash(Exception):
    """Stands in for the program being killed."""


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db_path(tmp_path):
    return f"sqlite:///{tmp_path / 'resolute.db'}"


@pytest.fixture
def sleeps():
    return []


def make_runner(llm, store, saver=None, sleeps=None, **kw):
    async def fake_sleep(seconds):
        if sleeps is not None:
            sleeps.append(seconds)
    return Runner(llm, store=store, checkpointer=saver or InMemorySaver(), sleep=fake_sleep, **kw)


def full_run(fake, store, statement, *, approve=True, sleeps=None, saver=None):
    async def go():
        async with fake.client() as llm:
            runner = make_runner(llm, store, saver, sleeps)
            await runner.start(TEXT, statement, CHOICES)
            if runner.awaiting is not None:
                await runner.resume(approve=approve)
            return runner
    return run(go())


def fake_tool(monkeypatch, behaviour):
    """Replace run_tool in the graph. `behaviour(name, call_number)` may raise; else the real tool runs."""
    calls: dict[str, int] = {}
    real = tools_mod.run_tool

    def tool(name, *a, **kw):
        calls[name] = calls.get(name, 0) + 1
        behaviour(name, calls[name])
        return real(name, *a, **kw)

    monkeypatch.setattr(exec_mod, "run_tool", tool)
    return calls


# ---------- A6: a run waiting for approval survives a restart ----------

def test_a6_approval_survives_a_restart(sample_bytes, db_path):
    saver = InMemorySaver()
    store = Store.connect(db_path)
    before = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN])

    async def first_process():
        async with before.client() as llm:
            runner = make_runner(llm, store, saver)
            await runner.start(TEXT, sample_bytes, CHOICES)
            return runner.goal_id, runner.awaiting

    goal_id, awaiting = run(first_process())
    assert awaiting is not None
    store.close()  # the program stops

    store = Store.connect(db_path)  # the program starts again
    assert store.unfinished_goals() == [goal_id]
    assert store.goal(goal_id)["status"] == "awaiting_approval"
    after = FakeSarvam(SummaryReply=[SUMMARY])

    async def second_process():
        async with after.client() as llm:
            runner = make_runner(llm, store, saver, goal_id=goal_id)
            assert await runner.load() == "awaiting"
            assert runner.awaiting == awaiting
            await runner.resume(approve=True)
            return runner

    runner = run(second_process())
    assert runner.result["status"] == "done"
    assert after.names() == ["SummaryReply"]  # intake and plan were not redone
    assert store.goal(goal_id)["status"] == "done" and store.unfinished_goals() == []
    (approval,) = store.rows("approvals")
    assert approval["decision"] == "approved"


def test_unfinished_runs_resume_when_the_program_starts(sample_bytes, db_path, monkeypatch):
    saver = InMemorySaver()
    store = Store.connect(db_path)
    crashed = []

    def crash_once(name, n):
        if name == "compare_futures" and not crashed:
            crashed.append(True)
            raise SimulatedCrash()

    calls = fake_tool(monkeypatch, crash_once)
    fake = FakeSarvam(GoalIntake=[GOAL, GOAL], PlannerReply=[GOOD_PLAN, GOOD_PLAN],
                      SummaryReply=[SUMMARY, SUMMARY])

    async def first_process():
        async with fake.client() as llm:
            running = make_runner(llm, store, saver)
            await running.start(TEXT, sample_bytes, CHOICES)
            with pytest.raises(SimulatedCrash):
                await running.resume(approve=True)
            waiting = make_runner(llm, store, saver)
            await waiting.start(TEXT, sample_bytes, CHOICES)
            return running.goal_id, waiting.goal_id

    crashed_goal, waiting_goal = run(first_process())
    assert store.goal(crashed_goal)["status"] == "running"
    asked = []

    async def second_process():
        async with fake.client() as llm:
            return await resume_unfinished(
                llm, store, saver, answer=lambda req: asked.append(req["goal"]) or {"approve": True})

    runners = run(second_process())
    assert {r.goal_id: r.result["status"] for r in runners} == {crashed_goal: "done", waiting_goal: "done"}
    assert asked == ["Buy a laptop"]  # only the waiting run asked again
    assert store.unfinished_goals() == []
    assert calls["analyze_spending"] == 2  # once per goal, never repeated after the crash


def test_a_finished_attempt_is_not_run_again_after_a_crash(sample_bytes, db_path, monkeypatch):
    saver = InMemorySaver()
    store = Store.connect(db_path)
    calls = fake_tool(monkeypatch, lambda name, n: None)
    real_finish = store.finish_attempt
    crashed = []

    def finish_then_crash(*a, **kw):
        real_finish(*a, **kw)  # the output is saved...
        if not crashed:
            crashed.append(True)
            raise SimulatedCrash()  # ...then the program dies before the checkpoint

    monkeypatch.setattr(store, "finish_attempt", finish_then_crash)
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])

    async def go():
        async with fake.client() as llm:
            runner = make_runner(llm, store, saver)
            await runner.start(TEXT, sample_bytes, CHOICES)
            with pytest.raises(SimulatedCrash):
                await runner.resume(approve=True)
            again = make_runner(llm, store, saver, goal_id=runner.goal_id)
            assert await again.load() == "unfinished"
            await again.continue_run()
            return again

    runner = run(go())
    assert runner.result["status"] == "done"
    assert calls["analyze_spending"] == 1
    assert sorted((a["task_id"].split(":")[1], a["number"]) for a in store.rows("attempts")) == \
        [("t1", 1), ("t2", 1)]


# ---------- A4: invalid plans are rejected and nothing is saved as work ----------

@pytest.mark.parametrize("bad", [CIRCULAR, UNKNOWN_TOOL])
def test_a4_invalid_plan_is_rejected(sample_bytes, store, bad, monkeypatch):
    calls = fake_tool(monkeypatch, lambda name, n: None)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[bad, bad]), store, sample_bytes,
                      approve=False)
    assert runner.result["status"] == "cancelled"  # the fixed plan was shown and rejected
    assert {t["tool"] for t in store.rows("tasks")} == {"analyze_spending", "compare_futures",
                                                          "create_reminders"}
    assert store.rows("attempts") == [] and calls == {}
    assert [e["type"] for e in store.events(runner.goal_id)].count("plan_rejected") == 2


# ---------- retry limits ----------

@pytest.mark.parametrize("status, retried", [(429, True), (503, True), (401, False), (402, False),
                                             (403, False), (432, False), (433, False), (500, False)])
def test_error_for_status(status, retried):
    """No tool's HTTP error stops the run; only Sarvam's key errors do (FatalToolError)."""
    err = error_for_status(status, "Tavily")
    assert isinstance(err, TransientToolError) == retried
    assert not isinstance(err, FatalToolError)
    assert retried or "can't help" in str(err)


def test_timeouts_are_retried_at_most_twice(sample_bytes, store, sleeps, monkeypatch):
    def always(name, n):
        if name == "analyze_spending":
            raise TransientToolError("timed out")

    calls = fake_tool(monkeypatch, always)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN]), store, sample_bytes,
                      sleeps=sleeps)
    tasks = runner.result["tasks"]
    assert calls == {"analyze_spending": 3} and sleeps == [2.0, 4.0]
    assert tasks["t1"]["status"] == "failed" and tasks["t2"]["status"] == "skipped"
    assert [e["type"] for e in store.events(runner.goal_id)].count("task_retry") == 2
    assert len(store.rows("attempts")) == 1  # retries happen inside one attempt


def test_a_429_that_clears_is_verified(sample_bytes, store, sleeps, monkeypatch):
    def twice(name, n):
        if name == "analyze_spending" and n <= 2:
            raise error_for_status(429, "Test API")

    fake_tool(monkeypatch, twice)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY]),
                      store, sample_bytes, sleeps=sleeps)
    assert runner.result["status"] == "done" and sleeps == [2.0, 4.0]


@pytest.mark.parametrize("status", [401, 402, 403])
def test_bad_key_or_no_credits_stops_without_retry(sample_bytes, store, sleeps, monkeypatch, status):
    """Sarvam 401, 402, 403 inside a tool become FatalToolError and stop the run."""
    def fatal(name, n):
        if name == "analyze_spending":
            raise FatalToolError(f"Sarvam rejected the request (HTTP {status}).")

    calls = fake_tool(monkeypatch, fatal)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN]), store, sample_bytes,
                      sleeps=sleeps)
    assert calls == {"analyze_spending": 1} and sleeps == []
    assert runner.result["status"] == "error" and str(status) in runner.result["message"]
    assert runner.result["tasks"]["t2"]["status"] == "skipped"
    assert store.goal(runner.goal_id)["status"] == "error"


def test_other_tool_errors_are_not_retried(sample_bytes, store, sleeps, monkeypatch):
    def broken(name, n):
        if name == "analyze_spending":
            raise ToolError("bad input")

    calls = fake_tool(monkeypatch, broken)
    full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN]), store, sample_bytes, sleeps=sleeps)
    assert calls == {"analyze_spending": 1} and sleeps == []


# ---------- a failed check is rerun once with the reason ----------

def _wrong_analysis(monkeypatch, wrong_times):
    real = tools_mod.analyze_spending
    count = []

    def analysis(txs):
        count.append(1)
        s = real(txs)
        if len(count) <= wrong_times:
            return s.model_copy(update={"total_debits": s.total_debits + 1})
        return s

    monkeypatch.setattr(tools_mod, "analyze_spending", analysis)
    return count


def test_failed_check_is_rerun_once_with_the_reason(sample_bytes, store, monkeypatch):
    count = _wrong_analysis(monkeypatch, wrong_times=99)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN]), store, sample_bytes)
    assert len(count) == 2
    assert runner.result["tasks"]["t1"]["status"] == "failed"
    rows = sorted(store.rows("attempts"), key=lambda a: a["number"])
    assert [a["number"] for a in rows] == [1, 2]
    assert rows[0]["reason"] is None and "total_debits" in rows[1]["reason"]
    retries = [e for e in store.events(runner.goal_id) if e["type"] == "task_retry"]
    assert len(retries) == 1 and "total_debits" in retries[0]["data"]["reason"]


def test_a_rerun_that_passes_is_verified(sample_bytes, store, monkeypatch):
    _wrong_analysis(monkeypatch, wrong_times=1)
    runner = full_run(FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY]),
                      store, sample_bytes)
    assert runner.result["status"] == "done"
    assert runner.result["tasks"]["t1"]["attempt"] == 2


# ---------- events are saved before they are shown ----------

def test_every_event_is_saved_before_it_is_shown(sample_bytes, store):
    shown = []
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])

    async def go():
        async with fake.client() as llm:
            runner = make_runner(llm, store)

            def show(event):
                shown.append(event)
                saved = store.events(runner.goal_id)
                assert any(e["type"] == event["type"] and e["data"] == event["data"] for e in saved)
            runner.on_event = show
            await runner.start(TEXT, sample_bytes, CHOICES)
            await runner.resume(approve=True)
    run(go())
    assert shown and shown[-1]["type"] == "run_finished"
    assert len(store.rows("events")) == len(shown)


# ---------- only redacted data is stored ----------

def test_no_raw_statement_text_is_stored(sample_bytes, store):
    extra = ("2026-09-12,UPI/RAHUL SHARMA/rahul@okaxis/PAYMENT,500,,\n"
             "2026-10-12,CHQ PAID PRIYA VERMA,700,,\n")
    statement = sample_bytes.rstrip(b"\n") + b"\n" + extra.encode()
    saver = InMemorySaver()
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner = full_run(fake, store, statement, saver=saver)
    assert runner.result["status"] == "done"
    stored = "".join(repr(store.rows(name)) for name in
                     ("sessions", "goals", "tasks", "attempts", "evidence", "approvals", "events"))
    stored += repr(saver.storage) + repr(saver.writes) + repr(saver.blobs)
    for raw in ("RAHUL", "SHARMA", "okaxis", "PRIYA", "VERMA", "9000000001",
                "2026-09-01,SALARY CREDIT ACME LABS"):
        assert raw not in stored, f"{raw!r} was stored"
