"""Tables (SRS section 9), URLs and connection errors. SQLite only; no real database."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.config import load_settings
from app.db import TABLES, DatabaseError, Store, attempts, database_urls


def test_tests_never_see_the_real_database_url():
    assert load_settings().database_url == ""


@pytest.mark.parametrize("raw", [
    "postgresql+psycopg://u:pw@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require",
    "postgresql://u:pw@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require",
    "postgres://u:pw@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require",
])
def test_both_url_forms_are_built_from_one_database_url(raw):
    sqlalchemy_url, conninfo = database_urls(raw)
    assert sqlalchemy_url == "postgresql+psycopg://u:pw@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require"
    assert conninfo == "postgresql://u:pw@ep-x.aws.neon.tech/db?sslmode=require&channel_binding=require"


@pytest.mark.parametrize("raw", ["", "mysql://u:s3cret-pw@host/db", "s3cret-pw"])
def test_bad_url_error_never_echoes_it(raw):
    with pytest.raises(ValueError) as err:
        database_urls(raw)
    assert "s3cret-pw" not in str(err.value) and "DATABASE_URL" in str(err.value)


def test_unreachable_database_error_hides_the_password():
    with pytest.raises(DatabaseError) as err:
        Store.connect("postgresql+psycopg://user:s3cret-pw@127.0.0.1:1/db")
    text = str(err.value) + repr(err.value) + str(err.value.__cause__ or "")
    assert "s3cret-pw" not in text and "127.0.0.1:1/db" not in str(err.value)


def test_all_section_9_tables_exist(store):
    assert set(TABLES) == {"sessions", "goals", "tasks", "attempts", "evidence", "approvals",
                           "artifacts", "events"}
    for name in TABLES:
        assert store.rows(name) == []


def _goal_with_task(store):
    session = store.create_session()
    goal = store.create_goal(session, "I want a ₹60,000 laptop")
    store.save_tasks(goal, [{"id": "t1", "title": "Analyse", "tool": "analyze_spending", "args": "{}",
                             "depends_on": [], "done_when": "check passes"}])
    return goal


def test_attempt_is_unique_by_task_and_number(store):
    goal = _goal_with_task(store)
    assert store.start_attempt(goal, "t1", 1) is None
    store.finish_attempt(goal, "t1", 1, status="done", output={"x": 1})
    assert store.start_attempt(goal, "t1", 1) == {"x": 1}  # reused, not run again
    assert len(store.rows("attempts")) == 1
    with pytest.raises(IntegrityError), store.engine.begin() as conn:
        conn.execute(attempts.insert().values(task_id=f"{goal}:t1", number=1, status="running"))


def test_saving_tasks_twice_keeps_one_copy(store):
    goal = _goal_with_task(store)
    store.save_tasks(goal, [{"id": "t1", "title": "Analyse", "tool": "analyze_spending", "args": "{}",
                             "depends_on": [], "done_when": "check passes"}])
    assert len(store.rows("tasks")) == 1


def test_events_are_saved_once_per_step_and_position(store):
    goal = _goal_with_task(store)
    first = store.add_events(goal, 3, [{"type": "a", "data": {}}, {"type": "b", "data": {"n": 1}}])
    again = store.add_events(goal, 3, [{"type": "a", "data": {}}, {"type": "b", "data": {"n": 1}}])
    assert [e["type"] for e in store.events(goal)] == ["a", "b"]
    assert [e["id"] for e in first] == [e["id"] for e in again]
    assert first[0]["id"] < first[1]["id"]


def test_unfinished_goals_are_running_or_awaiting_approval(store):
    session = store.create_session()
    ids = {}
    for status in ("running", "awaiting_approval", "done", "cancelled", "failed"):
        ids[status] = store.create_goal(session, status)
        store.set_goal(ids[status], status=status)
    assert sorted(store.unfinished_goals()) == sorted([ids["running"], ids["awaiting_approval"]])


def test_approval_request_and_decision(store):
    goal = _goal_with_task(store)
    store.request_approval(goal, "plan", {"tasks": []})
    store.request_approval(goal, "plan", {"tasks": []})
    store.decide_approval(goal, "plan", "approved")
    (row,) = store.rows("approvals")
    assert row["decision"] == "approved" and row["decided_at"] is not None


def test_delete_session_removes_everything_under_it(store):
    goal = _goal_with_task(store)
    store.start_attempt(goal, "t1", 1)
    store.add_events(goal, 0, [{"type": "a", "data": {}}])
    store.request_approval(goal, "plan", {})
    store.delete_session(store.goal(goal)["session_id"])
    for name in ("sessions", "goals", "tasks", "attempts", "approvals", "events"):
        assert store.rows(name) == [], name


@pytest.mark.parametrize("raw", ["postgresql+psycopg://user:password@host/dbname?sslmode=require",
                                 "postgresql://u:s3cret-pw@myproject/db"])
def test_the_example_placeholder_url_is_named_clearly(raw):
    with pytest.raises(ValueError, match="example value") as err:
        database_urls(raw)
    assert "s3cret-pw" not in str(err.value) and "myproject" not in str(err.value)


def test_runs_at_the_same_time_never_lose_each_others_rows_in_memory():
    """Graph nodes write from several threads. One shared connection let one run undo another's save."""
    from concurrent.futures import ThreadPoolExecutor

    store = Store.in_memory()

    def one_run(n: int) -> None:
        gid = store.create_goal(store.create_session(), f"goal {n}")
        store.save_tasks(gid, [{"id": "t1", "title": "t", "tool": "x", "args": {}, "depends_on": [],
                                "done_when": "d"}])
        for number in range(1, 6):
            store.start_attempt(gid, "t1", number)
            store.save_evidence(gid, "t1", number, [{"name": "c", "passed": True, "detail": "ok"}])

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one_run, range(40)))
    assert len(store.rows("goals")) == 40 and len(store.rows("evidence")) == 200
    store.close()
