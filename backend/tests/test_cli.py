"""Command line argument parsing. The run itself is covered by test_graph.py."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.cli import parse_args, render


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
