"""Plan validation (G3, G4). Code decides whether a plan may run."""

from __future__ import annotations

import pytest

from resolute.agent_models import PlannedTask
from resolute.amounts import extract_facts
from resolute.planning import topo_order, validate_plan

FACTS = extract_facts("I want a ₹60,000 laptop", price_text="₹60,000")


def task(id, tool, deps=(), args="{}"):
    return PlannedTask(id=id, title=f"Task {id}", tool=tool, args=args,
                       depends_on=list(deps), done_when="its check passes")


GOOD = [task("t1", "analyze_spending"), task("t2", "compare_futures", ["t1"])]


def errors(tasks, facts=FACTS, has_statement=True):
    return validate_plan(tasks, facts, has_statement=has_statement)


def test_good_plan_has_no_errors():
    assert errors(GOOD) == []


def test_circular_plan_is_rejected():
    tasks = [task("t1", "analyze_spending", ["t2"]), task("t2", "compare_futures", ["t1"])]
    errs = errors(tasks)
    assert any("circular" in e for e in errs), errs


def test_self_dependency_is_circular():
    tasks = [task("t1", "analyze_spending", ["t1"]), task("t2", "compare_futures", ["t1"])]
    assert any("circular" in e for e in errors(tasks))


def test_unknown_tool_is_rejected_by_name():
    errs = errors(GOOD + [task("t3", "book_flight", ["t2"])])
    assert any("book_flight" in e and "unknown tool" in e for e in errs), errs


@pytest.mark.parametrize("args", ['{"colour": "red"}', '{"price": "abc"}', "not json", "[1, 2]"])
def test_invalid_arguments_are_rejected(args):
    errs = errors([GOOD[0], task("t2", "compare_futures", ["t1"], args)])
    assert any("invalid arguments" in e for e in errs), errs


def test_made_up_price_is_rejected():
    errs = errors([GOOD[0], task("t2", "compare_futures", ["t1"], '{"price": "55000"}')])
    assert any("price" in e and "your words" in e for e in errs), errs


def test_made_up_rate_is_rejected():
    errs = errors([GOOD[0], task("t2", "compare_futures", ["t1"], '{"annual_rate_percent": "12"}')])
    assert any("annual_rate_percent" in e for e in errs), errs


def test_args_equal_to_the_facts_are_allowed():
    args = '{"price": "60000", "annual_rate_percent": "16", "tenure_months": 12}'
    assert errors([GOOD[0], task("t2", "compare_futures", ["t1"], args)]) == []


@pytest.mark.parametrize("n", [1, 8])
def test_plan_needs_2_to_7_tasks(n):
    tasks = [task(f"t{i}", "analyze_spending") for i in range(n)]
    assert any("2 to 7 tasks" in e for e in errors(tasks))


def test_unknown_dependency_and_duplicate_ids():
    errs = errors([task("t1", "analyze_spending"), task("t1", "compare_futures", ["t9"])])
    assert any("t9" in e for e in errs) and any("unique" in e for e in errs)


def test_futures_must_depend_on_analysis():
    errs = errors([task("t1", "analyze_spending"), task("t2", "compare_futures")])
    assert any("must depend on" in e for e in errs)


def test_futures_needs_a_price():
    errs = errors(GOOD, facts=extract_facts("I want a laptop"))
    assert any("price" in e for e in errs)


def test_analysis_needs_a_statement():
    assert any("statement" in e for e in errors(GOOD, has_statement=False))


def test_topo_order_runs_dependencies_first():
    tasks = [task("b", "compare_futures", ["a"]), task("a", "analyze_spending")]
    assert [t.id for t in topo_order(tasks)] == ["a", "b"]
