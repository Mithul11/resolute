"""Speak your mind, sort and task plan, with fakes: works, fails safely, sends no private data."""

from __future__ import annotations

import asyncio
import json
from datetime import date

import pytest

from app.duedate import read_due
from app.mind import FALLBACK_NOTE, MindError, from_text, from_voice
from app.sort import sort_items
from app.taskplan import MODEL, RESCUE, RETRY, TEMPLATE, check_steps, make_plan, place
from tests.test_graph import FakeSarvam
from tests.test_voice import wav

TODAY = date(2026, 12, 26)  # a Saturday
PRIVATE = "Call 9876543210 and pay ravi.k@okaxis by Friday"


def run(fake, fn):
    async def go():
        async with fake.client() as llm:
            return await fn(llm)
    return asyncio.run(go())


def dictate_reply(items, text="My project report is due Friday, and I also want a laptop.", degraded=None):
    return {"text": text, "transcript": text, "language_code": "en-IN",
            "output": {"text": json.dumps({"items": items}), "degraded": degraded}}


# ---------- speak your mind ----------

def test_a_recording_becomes_items_with_checked_due_words():
    fake = FakeSarvam(**{"/v2/dictate": [dictate_reply([
        {"text": "project report", "due_words": "Friday"},
        {"text": "laptop", "due_words": "next month"}])]})  # "next month" was never said
    r = run(fake, lambda c: from_voice(c, wav(3)))
    assert r.source == "voice" and r.heard.startswith("My project report") and r.language == "en-IN"
    assert r.items == [{"id": "i1", "text": "project report", "due_words": "Friday"},
                       {"id": "i2", "text": "laptop", "due_words": None}]
    assert r.seconds == 3.0 and r.note is None
    assert "output_rules" in fake.requests[0] and "due_words" in fake.requests[0]


@pytest.mark.parametrize("reply", [
    dictate_reply([], degraded="llm_timeout"),
    {"text": "Finish the report", "output": {"text": "not json"}},
    {"text": "Finish the report"}])
def test_an_unsplit_recording_becomes_one_item_to_edit(reply):
    r = run(FakeSarvam(**{"/v2/dictate": [reply]}), lambda c: from_voice(c, wav(2)))
    assert len(r.items) == 1 and r.items[0]["due_words"] is None and r.note == FALLBACK_NOTE


@pytest.mark.parametrize("data, message", [(wav(29), "limit is 28 seconds"), (b"OggS" + b"\0" * 40, "WAV or M4A"),
                                           (b"", "empty")])
def test_bad_recordings_are_refused_before_any_request(data, message):
    fake = FakeSarvam()
    with pytest.raises(MindError, match=message):
        run(fake, lambda c: from_voice(c, data))
    assert fake.requests == []


def test_a_failed_dictate_call_asks_to_try_again_or_type():
    with pytest.raises(MindError, match="try again, or type it"):
        run(FakeSarvam(**{"/v2/dictate": [503, 503, 503, 503]}), lambda c: from_voice(c, wav(2)))


def test_typed_text_is_split_and_private_numbers_never_reach_the_model():
    fake = FakeSarvam(MindItems=[{"items": [{"text": "Call [PHONE]", "due_words": None},
                                            {"text": "Pay [UPI_ID]", "due_words": "by Friday"}]}])
    r = run(fake, lambda c: from_text(c, PRIVATE))
    assert [i["due_words"] for i in r.items] == [None, "by Friday"] and r.source == "text"
    sent = fake.requests[0]
    assert "9876543210" not in sent and "ravi.k@okaxis" not in sent and "[PHONE]" in sent


def test_typed_text_falls_back_to_one_item_when_the_model_fails():
    r = run(FakeSarvam(MindItems=["not json", "not json"]), lambda c: from_text(c, "Finish my report"))
    assert r.items == [{"id": "i1", "text": "Finish my report", "due_words": None}] and r.note == FALLBACK_NOTE


def test_at_most_ten_items_are_kept():
    many = [{"text": f"task {n}", "due_words": None} for n in range(15)]
    r = run(FakeSarvam(MindItems=[{"items": many}]), lambda c: from_text(c, "lots"))
    assert len(r.items) == 10


# ---------- sort (Prism) ----------

ITEMS = [{"id": "i1", "text": "project report"}, {"id": "i2", "text": "60000 rupee laptop"},
         {"id": "i3", "text": "I feel tired"}]


def answer(task, money, thought, choice="task", confidence=0.5):
    return {"type": "choice", "choice": choice, "confidence": confidence,
            "probabilities": {"task": task, "money_goal": money, "thought": thought}}


def test_code_sorts_by_probability_and_asks_below_the_threshold():
    fake = FakeSarvam(**{"/v2/systemone": [{"answers": {
        "q0": answer(0.97, 0.01, 0.02, confidence=0.958),
        "q1": answer(0.10, 0.80, 0.10, choice="task"),  # Prism's `choice` is ignored: code picks
        "q2": answer(0.30, 0.10, 0.60, choice="thought")}}]})
    items, note = run(fake, lambda c: sort_items(c, ITEMS, 0.80))
    assert note is None
    assert [(i["kind"], i["suggested"], i["needs_you"]) for i in items] == [
        ("task", "task", False), ("money_goal", "money_goal", False), (None, "thought", True)]
    assert items[0]["probability"] == 0.97 and items[0]["confidence"] == 0.958
    assert '"model":"sarvam-prism"' in fake.requests[0] and '"q2"' in fake.requests[0]


def test_a_failed_or_odd_prism_reply_leaves_the_choice_to_the_user():
    items, note = run(FakeSarvam(**{"/v2/systemone": [404]}), lambda c: sort_items(c, ITEMS, 0.8))
    assert all(i["needs_you"] and i["kind"] is None for i in items) and "choose" in note
    odd = {"answers": {"q0": {"probabilities": {"task": 0.9}}, "q1": answer(1.5, 0, 0), "q2": None}}
    items, note = run(FakeSarvam(**{"/v2/systemone": [odd]}), lambda c: sort_items(c, ITEMS, 0.8))
    assert note is None and all(i["needs_you"] for i in items)


def test_sort_sends_no_private_numbers():
    fake = FakeSarvam(**{"/v2/systemone": [{"answers": {"q0": answer(0.9, 0.05, 0.05)}}]})
    run(fake, lambda c: sort_items(c, [{"id": "i1", "text": PRIVATE, "due_words": "by Friday"}], 0.8,
                                   context=PRIVATE))
    sent = fake.requests[0]
    assert "9876543210" not in sent and "okaxis" not in sent
    assert "What the person said: Call [PHONE]" in sent and "(due: by Friday)" in sent


# ---------- due dates, read by code ----------

@pytest.mark.parametrize("words, want", [
    ("Friday", "2027-01-01"), ("by friday", "2027-01-01"), ("Saturday", "2026-12-26"),
    ("next Saturday", "2027-01-02"), ("tomorrow", "2026-12-27"), ("day after tomorrow", "2026-12-28"),
    ("in 3 days", "2026-12-29"), ("in 2 weeks", "2027-01-09"), ("1 January 2027", "2027-01-01"),
    ("Jan 5", "2027-01-05"), ("5th Jan", "2027-01-05"), ("1 December", "2027-12-01"),
    ("2027-02-01", "2027-02-01"), ("शुक्रवार तक", "2027-01-01"), ("कल", "2026-12-27"),
    ("நாளை", "2026-12-27"), ("today", "2026-12-26"),
    ("someday", None), ("", None), (None, None), ("2026-12-01", None), ("31 February", None)])
def test_due_words_are_read_by_code(words, want):
    got = read_due(words, TODAY)
    assert (got.isoformat() if got else None) == want


# ---------- task plan ----------

def steps(*minutes, kind="you_do_it"):
    return [{"text": f"Step {i}", "minutes": m, "type": kind} for i, m in enumerate(minutes, 1)]


@pytest.mark.parametrize("plan, due, reason", [
    (steps(10, 20), None, "needs 3 to 5"), (steps(10, 20, 20, 20, 20, 20), None, "needs 3 to 5"),
    (steps(15, 20, 20), None, "first step takes 15"), (steps(10, 61, 20), None, "more than 60"),
    (steps(10, 20, 20, kind="shopping"), None, "unknown type"), (steps(10, 0, 20), None, "1 or more"),
    (steps(10, 60, 60, 60), TODAY, "runs past the due date")])
def test_code_rejects_a_bad_plan_with_a_reason(plan, due, reason):
    assert reason in check_steps(plan, today=TODAY, due=due, per_day=120)


def test_steps_are_placed_at_most_the_daily_minutes_apart():
    assert place(steps(10, 60, 60, 30), TODAY, 120) == ["2026-12-26", "2026-12-26", "2026-12-27", "2026-12-27"]


def plan(fake, *, due=date(2027, 1, 1), force=False, per_day=120, task="Project report"):
    return run(fake, lambda c: make_plan(c, task, due=due, today=TODAY, per_day=per_day,
                                         rescue_model="deepseekv4.1-flash-1214", force_rescue=force))


GOOD = {"steps": steps(10, 45, 30)}
BAD = {"steps": steps(30, 45, 30)}


def test_a_good_plan_is_used_and_placed_on_days():
    fake = FakeSarvam(PlanReply=[GOOD])
    r = plan(fake)
    assert r.how == MODEL and r.fits is True and r.rejected == [] and r.total_minutes == 85
    assert [s["day"] for s in r.steps] == ["2026-12-26"] * 3 and r.steps[0]["n"] == 1
    assert "at most 840 minutes" in fake.requests[0]  # code worked out the time available


def test_a_rejected_plan_goes_back_once_with_codes_reason():
    fake = FakeSarvam(PlanReply=[BAD, GOOD])
    r = plan(fake)
    assert r.how == RETRY and "first step takes 30" in r.rejected[0]["reason"]
    assert "Code rejected this plan: the first step takes 30" in fake.requests[1]


def test_two_rejections_go_to_token_factory_with_thinking_off():
    fake = FakeSarvam(PlanReply=[BAD, BAD, GOOD])
    r = plan(fake)
    assert r.how == RESCUE and len(r.rejected) == 2
    first, rescue = json.loads(fake.requests[0]), json.loads(fake.requests[2])
    assert rescue["model"] == "deepseekv4.1-flash-1214" and rescue["reasoning_effort"] == "none"
    assert first["model"] == "sarvam-105b" and "reasoning_effort" not in first


def test_when_everything_fails_the_template_is_used():
    r = plan(FakeSarvam(PlanReply=[BAD, "not json", "not json", BAD]))
    assert r.how == TEMPLATE and len(r.rejected) == 3 and r.fits is True
    assert "model call failed" in r.rejected[1]["reason"]


def test_force_rescue_skips_the_105b_tries_and_says_so():
    fake = FakeSarvam(PlanReply=[GOOD])
    r = plan(fake, force=True)
    assert r.how == RESCUE and r.forced
    assert [x["reason"] for x in r.rejected] == ["forced for the demo (FORCE_RESCUE)"] * 2
    assert len(fake.requests) == 1 and json.loads(fake.requests[0])["model"] == "deepseekv4.1-flash-1214"


def test_a_plan_that_cannot_fit_says_so_honestly():
    r = plan(FakeSarvam(PlanReply=[BAD, BAD, BAD]), due=TODAY, per_day=60)
    assert r.how == TEMPLATE and r.fits is False and "more time" in r.note


def test_the_plan_request_sends_no_private_numbers():
    fake = FakeSarvam(PlanReply=[GOOD])
    plan(fake, task=PRIVATE)
    assert "9876543210" not in fake.requests[0] and "okaxis" not in fake.requests[0]
