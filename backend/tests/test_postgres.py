"""A6 and reconnects against a real Postgres. Skipped unless TEST_DATABASE_URL is set.

Never uses DATABASE_URL. Each test cleans up its own rows and checkpoints.
"""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_graph import CHOICES, GOAL, GOOD_PLAN, SUMMARY, FakeSarvam

from resolute.config import ENV_FILE, read_env_file
from resolute.persistence import open_persistence, run_async
from resolute.runner import Runner

TEST_URL = os.environ.get("TEST_DATABASE_URL") or read_env_file(ENV_FILE).get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set TEST_DATABASE_URL to run the Postgres tests")
TEXT = "I want a ₹60,000 laptop"


async def _no_sleep(_):
    return None


async def _cleanup(store, saver, goal_id):
    session_id = store.goal(goal_id)["session_id"]
    await saver.adelete_thread(goal_id)
    store.delete_session(session_id)


def test_postgres_a6_approval_survives_a_restart(sample_bytes):
    app = f"resolute-test-{uuid4().hex[:8]}"

    async def first_process():
        async with open_persistence(TEST_URL, application_name=app) as (store, saver, saved):
            assert saved
            async with FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN]).client() as llm:
                runner = Runner(llm, store=store, checkpointer=saver, sleep=_no_sleep)
                await runner.start(TEXT, sample_bytes, CHOICES)
                return runner.goal_id, runner.awaiting

    goal_id, awaiting = run_async(first_process())  # every connection is closed here
    assert awaiting is not None

    async def second_process():
        async with open_persistence(TEST_URL, application_name=app) as (store, saver, _):
            try:
                assert goal_id in store.unfinished_goals()
                async with FakeSarvam(SummaryReply=[SUMMARY]).client() as llm:
                    runner = Runner(llm, store=store, checkpointer=saver, goal_id=goal_id, sleep=_no_sleep)
                    assert await runner.load() == "awaiting"
                    assert runner.awaiting == awaiting
                    await runner.resume(approve=True)
                return runner.result["status"], store.goal(goal_id)["status"]
            finally:
                await _cleanup(store, saver, goal_id)

    assert run_async(second_process()) == ("done", "done")


def test_postgres_reconnects_after_connections_are_dropped(sample_bytes):
    """Neon closes idle connections when it sleeps. Drop ours mid-run; the run must carry on."""
    app = f"resolute-test-{uuid4().hex[:8]}"

    async def go():
        async with open_persistence(TEST_URL, application_name=app) as (store, saver, _):
            fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
            async with fake.client() as llm:
                runner = Runner(llm, store=store, checkpointer=saver, sleep=_no_sleep)
                await runner.start(TEXT, sample_bytes, CHOICES)
                try:
                    with store.engine.begin() as conn:  # only this test's own connections
                        conn.execute(text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE application_name = :app AND pid <> pg_backend_pid()"), {"app": app})
                except Exception as exc:  # no permission on this database
                    await _cleanup(store, saver, runner.goal_id)
                    pytest.skip(f"can't drop connections here ({type(exc).__name__})")
                store.engine.dispose()  # SQLAlchemy's own pooled connections go too
                try:
                    await runner.resume(approve=True)
                    return runner.result["status"]
                finally:
                    await _cleanup(store, saver, runner.goal_id)

    assert run_async(go()) == "done"
