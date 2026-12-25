"""The command line: arguments, answers to pauses, released files. Runs: test_graph.py."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal as D

import pytest

from resolute import cli
from resolute.cli import make_answer, parse_args, render, write_released


def test_cuts_and_unused_from_flags():
    args, choices = parse_args(["I want a ₹60,000 laptop", "s.csv", "--cut", "Food delivery=2500",
                                "--cut", "Shopping=500", "--unused", "CINEBOX,gympass"])
    assert args.goal == "I want a ₹60,000 laptop" and args.statement == "s.csv"
    assert choices.cuts == {"Food delivery": D("2500"), "Shopping": D("500")}
    assert choices.unused == ["CINEBOX", "GYMPASS"]


def test_no_flags_means_no_cuts_and_nothing_unused():
    _, choices = parse_args(["goal", "s.csv"])
    assert choices.cuts == {} and choices.unused == []


@pytest.mark.parametrize("bad", ["Food delivery", "Food delivery=abc", "Food delivery=-5"])
def test_bad_cut_is_refused(bad):
    with pytest.raises(SystemExit):
        parse_args(["goal", "s.csv", "--cut", bad])


def test_render_shows_each_event_on_one_line():
    line = render({"type": "task_verified", "data": {"task": "t1"}})
    assert line.startswith("[task_verified]") and "t1" in line


# ---------- --yes approves only the new goal's plan ----------

PLAN_REQ = {"kind": "plan", "goal": "Buy a laptop", "tasks": [], "values": []}
RELEASE_REQ = {"kind": "release", "task": "t4", "filename": "resolute-savings-plan.ics", "events": 7,
               "first": "2027-01-01", "last": "2027-07-01", "monthly": "₹9,000", "plan": "cut spending"}
PRICE_REQ = {"kind": "price", "task": "t3", "reason": "Couldn't reach the price search.",
             "again": False, "question": "Type a price."}


def answers_from(monkeypatch, *typed):
    queue = list(typed)
    asked = []

    def fake_input(prompt=""):
        asked.append(prompt)
        if not queue:
            raise EOFError
        return queue.pop(0)
    monkeypatch.setattr("builtins.input", fake_input)
    return asked


def test_yes_approves_the_new_plan_without_asking(monkeypatch):
    asked = answers_from(monkeypatch)
    assert make_answer(True)(PLAN_REQ) == {"approve": True} and asked == []


def test_yes_never_releases_a_file_or_types_a_price(monkeypatch):
    asked = answers_from(monkeypatch, "n", "54,990")
    answer = make_answer(True)
    assert answer(RELEASE_REQ) == {"approve": False}
    assert answer(PRICE_REQ) == {"price": "54,990"}
    assert len(asked) == 2


def test_no_one_to_ask_leaves_the_run_waiting(monkeypatch):
    answers_from(monkeypatch)
    assert make_answer(False)(PLAN_REQ) is None


def test_resumed_runs_are_never_approved_by_yes(monkeypatch):
    """main() with --yes resumes an old run waiting for approval: it must still ask."""
    seen = {}

    class Store:
        def unfinished_goals(self):
            return ["old-goal"]

    @asynccontextmanager
    async def persistence_with_store(url):
        yield Store(), object(), True

    class NoSarvam:
        def __init__(self, settings):
            pass

        async def __aenter__(self):
            return object()

        async def __aexit__(self, *exc):
            return None

    async def fake_resume(llm, store, saver, *, answer, **kw):
        seen["plan"] = answer(PLAN_REQ)
        return []

    monkeypatch.setattr(cli, "open_persistence", persistence_with_store)
    monkeypatch.setattr(cli, "SarvamClient", NoSarvam)
    monkeypatch.setattr(cli, "resume_unfinished", fake_resume)
    asked = answers_from(monkeypatch, "")  # the user just presses Enter
    assert asyncio.run(cli.main(["--yes"])) == 0
    assert seen["plan"] == {"approve": False} and len(asked) == 1


def test_only_approved_files_are_written(tmp_path):
    output = {"filename": "../resolute-savings-plan.ics", "ics": "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"}
    result = {"tasks": {"t4": {"attempt": 1, "release": "approved"},
                        "t5": {"attempt": 1, "release": "rejected"}},
              "outputs": {"t4:1": output, "t5:1": {**output, "filename": "other.ics"}}}
    written = write_released(result, tmp_path / "out")
    assert written == [tmp_path / "out" / "resolute-savings-plan.ics"]  # no path tricks


def test_release_shows_start_now_beside_start_later(monkeypatch, capsys):
    asked = answers_from(monkeypatch, "y")
    lines = ["Start now or later? Assumes nothing is saved while you wait.",
             "  Start now:          goal reached in July 2027"]
    assert make_answer(True)({**RELEASE_REQ, "waiting": lines}) == {"approve": True}
    out = capsys.readouterr().out
    assert lines[0] in out and lines[1] in out
    assert asked == ["Start now: release this calendar file? [y/N] "]
