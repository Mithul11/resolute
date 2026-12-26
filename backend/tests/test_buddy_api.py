"""The buddy endpoints over HTTP, with fakes: features, speak your mind, sort, plan, calendar."""

from __future__ import annotations

import json

import pytest

from tests.test_api import KEYS, Api
from tests.test_buddy import GOOD, answer, dictate_reply
from tests.test_graph import FakeSarvam
from tests.test_voice import wav


def api(store, fake=None, **settings):
    return Api(store, fake=fake or FakeSarvam(), **settings)


def no_keys(a):
    assert not any(k.encode() in b for b in a.bodies for k in KEYS)


def test_features_say_what_is_on(store):
    with api(store) as a:
        body = a.call("GET", "/api/features").json()
    assert body["prism_threshold"] == 0.8
    assert body["notes_privacy"] == ("We remove UPI IDs and card, account and phone numbers from your notes. "
                                     "Names you type or say are sent to Sarvam, and voice clips are sent as recorded.")
    f = body["features"]
    assert f["speak"] and f["sort"] and f["task_plan"] and f["money"]
    assert not f["research"] and not f["voice_agent"] and not f["explainer"]
    assert f["check_in"] and f["festival"] and f["nudge"] and f["task_sheet"]


def test_speak_your_mind_by_voice_and_by_text(store):
    fake = FakeSarvam(**{"/v2/dictate": [dictate_reply([{"text": "project report", "due_words": "Friday"}])]},
                      MindItems=[{"items": [{"text": "buy a laptop", "due_words": None}]}])
    with api(store, fake) as a:
        voice = a.call("POST", "/api/mind", files={"audio": ("mind.wav", wav(3), "audio/wav")}).json()
        text = a.call("POST", "/api/mind", data={"text": "I want to buy a laptop"}).json()
        no_keys(a)
    assert voice["source"] == "voice" and voice["items"][0] == {"id": "i1", "text": "project report",
                                                                 "due_words": "Friday"}
    assert text["source"] == "text" and text["heard"] is None and text["items"][0]["text"] == "buy a laptop"


@pytest.mark.parametrize("kw, status, message", [
    ({}, 400, "not both"),
    ({"data": {"text": "x"}, "files": {"audio": ("a.wav", wav(1), "audio/wav")}}, 400, "not both"),
    ({"data": {"text": "   "}}, 400, "1 to 1000"),
    ({"files": {"audio": ("a.wav", wav(29), "audio/wav")}}, 422, "28 seconds"),
])
def test_bad_mind_requests_get_a_reason(store, kw, status, message):
    with api(store) as a:
        r = a.call("POST", "/api/mind", **kw)
    assert r.status_code == status and message in r.json()["error"]


def test_speak_has_its_own_daily_limit(store):
    fake = FakeSarvam(MindItems=[{"items": [{"text": "a", "due_words": None}]}])
    with api(store, fake, visitor_daily_limit=1) as a:
        assert a.call("POST", "/api/mind", data={"text": "first"}).status_code == 200
        r = a.call("POST", "/api/mind", data={"text": "second"})
    assert r.status_code == 429 and "recordings or notes" in r.json()["error"] and len(fake.requests) == 1


def test_sort_over_http(store):
    fake = FakeSarvam(**{"/v2/systemone": [{"answers": {"q0": answer(0.97, 0.01, 0.02),
                                                        "q1": answer(0.5, 0.4, 0.1)}}]})
    with api(store, fake) as a:
        body = a.call("POST", "/api/sort", json={"items": [{"id": "i1", "text": "report"},
                                                           {"id": "i2", "text": "hmm"}]}).json()
    assert body["threshold"] == 0.8 and [i["kind"] for i in body["items"]] == ["task", None]
    assert body["items"][1]["needs_you"] is True


def test_a_plan_reads_the_due_words_and_asks_to_confirm(store):
    with api(store, FakeSarvam(PlanReply=[GOOD])) as a:
        body = a.call("POST", "/api/plan", json={"task": "Project report", "due_words": "Friday"}).json()
    # the tests' clock is NOW from test_prices_reminders; Friday is read from it by code
    assert body["how"] == "model" and body["due_date_source"] == "read from your words"
    assert body["confirm_due_date"] is True and body["fits"] is True and len(body["steps"]) == 3


def test_a_confirmed_due_date_wins_and_a_past_one_is_refused(store):
    with api(store, FakeSarvam(PlanReply=[GOOD])) as a:
        body = a.call("POST", "/api/plan", json={"task": "Report", "due_words": "Friday",
                                                 "due_date": "2030-01-01"}).json()
        past = a.call("POST", "/api/plan", json={"task": "Report", "due_date": "2000-01-01"})
    assert body["due_date"] == "2030-01-01" and body["due_date_source"] == "you"
    assert body["confirm_due_date"] is False
    assert past.status_code == 400 and "in the past" in past.json()["error"]


def test_the_calendar_is_made_only_from_a_plan_code_made(store):
    with api(store, FakeSarvam(PlanReply=[GOOD])) as a:
        plan = a.call("POST", "/api/plan", json={"task": "Project report"}).json()
        ok = a.call("POST", "/api/plan/calendar", json={"task": plan["task"], "steps": plan["steps"]})
        moved = [dict(s, minutes=90) if s["n"] == 2 else s for s in plan["steps"]]
        bad = a.call("POST", "/api/plan/calendar", json={"task": plan["task"], "steps": moved})
    assert ok.status_code == 200 and ok.headers["content-type"].startswith("text/calendar")
    assert ok.text.count("BEGIN:VEVENT") == 3 and "Step 1: Step 1 (10 min)" in ok.text
    assert bad.status_code == 400 and "more than 60" in bad.json()["error"]


def test_a_feature_that_is_off_is_refused(store):
    with api(store, feature_task_plan=False, feature_speak=False) as a:
        r = a.call("POST", "/api/plan", json={"task": "x"})
        m = a.call("POST", "/api/mind", data={"text": "x"})
        f = a.call("GET", "/api/features").json()["features"]
    assert r.status_code == m.status_code == 503 and not f["task_plan"] and not f["speak"]


def test_force_rescue_cannot_be_set_by_a_request(store):
    fake = FakeSarvam(PlanReply=[GOOD])
    with api(store, fake) as a:
        body = a.call("POST", "/api/plan", json={"task": "Report", "force_rescue": True}).json()
    assert body["forced"] is False and json.loads(fake.requests[0])["model"] == "sarvam-105b"
