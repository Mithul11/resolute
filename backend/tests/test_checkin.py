"""Check-in: Done shows the next step (code only); Stuck gets one smaller step of 5 minutes or less."""

from __future__ import annotations

import pytest

from app.checkin import TEMPLATE_TEXT, check_small, limit_for, next_step, smaller_step
from tests.test_buddy import PRIVATE, run
from tests.test_buddy_api import api, no_keys
from tests.test_graph import FakeSarvam
from tests.test_voice import wav

STEPS = [{"text": "Open the report template", "minutes": 10},
         {"text": "Write the introduction", "minutes": 40},
         {"text": "Add the sales figures", "minutes": 3}]
SMALL = {"text": "Write one sentence about what the report covers", "minutes": 4, "type": "you_do_it"}
BODY = {"task": "Project report", "steps": STEPS, "current": 2, "status": "stuck",
        "reason": "I don't know how to start"}


# ---------- code's rules ----------

def test_done_gives_the_next_step_then_all_done():
    assert next_step(STEPS, 1) == {"all_done": False, "next": {"n": 2, **STEPS[1]}}
    assert next_step(STEPS, 3) == {"all_done": True, "next": None}


def test_the_smaller_step_is_at_most_5_minutes_and_shorter_than_the_stuck_one():
    assert limit_for(40) == 5 and limit_for(3) == 2 and limit_for(1) == 1


@pytest.mark.parametrize("step, reason", [
    ({**SMALL, "minutes": 6}, "must take 1 to 5"),
    ({**SMALL, "minutes": 0}, "must take 1 to 5"),
    ({**SMALL, "text": "   "}, "no text"),
    ({**SMALL, "text": "..."}, "placeholder"),
    ({**SMALL, "text": "Write the introduction"}, "same as the one"),
    ({**SMALL, "text": "Stop being lazy and write a line"}, "blaming word"),
    ({**SMALL, "text": "No more excuses: write one line"}, "blaming word"),
])
def test_code_rejects_a_step_that_breaks_a_rule(step, reason):
    assert reason in check_small(step, STEPS[1])


# ---------- stuck: works, retries, fails ----------

def test_stuck_gets_one_smaller_step():
    fake = FakeSarvam(SmallStep=[SMALL])
    r = run(fake, lambda c: smaller_step(c, "Project report", STEPS[1], "I don't know how to start"))
    assert r.how == "model" and r.step == SMALL and r.rejected == []
    assert "5 minutes or less" in fake.requests[0] and "I don't know how to start" in fake.requests[0]


def test_a_rejected_step_goes_back_once_with_codes_reason():
    fake = FakeSarvam(SmallStep=[{**SMALL, "minutes": 15}, SMALL])
    r = run(fake, lambda c: smaller_step(c, "Project report", STEPS[1], None))
    assert r.how == "retry" and r.step["minutes"] == 4
    assert "must take 1 to 5" in r.rejected[0]["reason"] and "must take 1 to 5" in fake.requests[1]


def test_two_bad_steps_give_the_kind_template():
    fake = FakeSarvam(SmallStep=[{**SMALL, "minutes": 15}, {**SMALL, "text": "You are lazy"}])
    r = run(fake, lambda c: smaller_step(c, "Project report", STEPS[2], None))
    assert r.how == "template" and r.step == {"text": TEMPLATE_TEXT, "minutes": 2, "type": "you_do_it"}
    assert len(r.rejected) == 2


def test_a_failed_model_call_still_gives_a_step():
    fake = FakeSarvam(SmallStep=["not json", "still not json"])
    r = run(fake, lambda c: smaller_step(c, "Project report", STEPS[1], None))
    assert r.how == "template" and r.step["minutes"] == 5 and "model call failed" in r.rejected[0]["reason"]


def test_stuck_sends_no_private_numbers():
    fake = FakeSarvam(SmallStep=[SMALL])
    run(fake, lambda c: smaller_step(c, PRIVATE, {"text": PRIVATE, "minutes": 20}, PRIVATE))
    sent = fake.requests[0]
    assert "9876543210" not in sent and "okaxis" not in sent and "[PHONE]" in sent


# ---------- over HTTP ----------

def test_done_over_http_makes_no_model_call_and_uses_no_limit(store):
    fake = FakeSarvam()
    with api(store, fake, visitor_daily_limit=1) as a:
        for _ in range(3):
            r = a.call("POST", "/api/checkin", json={**BODY, "status": "done"})
            assert r.status_code == 200 and r.json()["next"]["n"] == 3
    assert fake.requests == []


def test_stuck_over_http(store):
    fake = FakeSarvam(SmallStep=[SMALL])
    with api(store, fake) as a:
        body = a.call("POST", "/api/checkin", json=BODY).json()
        no_keys(a)
    assert body["status"] == "stuck" and body["current"] == 2 and body["step"] == SMALL and body["how"] == "model"


@pytest.mark.parametrize("change, status", [
    ({"current": 4}, 400), ({"status": "maybe"}, 422), ({"reason": "x" * 301}, 422),
    ({"steps": [{"text": "a", "minutes": 0}], "current": 1}, 422),
])
def test_bad_checkins_are_refused(store, change, status):
    with api(store) as a:
        assert a.call("POST", "/api/checkin", json={**BODY, **change}).status_code == status


def test_stuck_has_its_own_daily_limit(store):
    fake = FakeSarvam(SmallStep=[SMALL])
    with api(store, fake, visitor_daily_limit=1) as a:
        assert a.call("POST", "/api/checkin", json=BODY).status_code == 200
        r = a.call("POST", "/api/checkin", json=BODY)
    assert r.status_code == 429 and "check-ins" in r.json()["error"] and len(fake.requests) == 1


def test_a_spoken_reason_is_written_down_for_the_person_to_confirm(store):
    fake = FakeSarvam(**{"/speech-to-text": [{"transcript": "मुझे शुरू करना नहीं आता", "language_code": "hi-IN"}]})
    with api(store, fake) as a:
        body = a.call("POST", "/api/checkin/hear", files={"audio": ("s.wav", wav(3), "audio/wav")}).json()
        no_keys(a)
    assert body == {"heard": "मुझे शुरू करना नहीं आता", "language": "hi-IN", "confirm": True}
    assert "saaras:v4" in fake.requests[0]


def test_a_failed_hearing_says_to_type_it(store):
    fake = FakeSarvam(**{"/speech-to-text": [400]})
    with api(store, fake) as a:
        r = a.call("POST", "/api/checkin/hear", files={"audio": ("s.wav", wav(3), "audio/wav")})
        long = a.call("POST", "/api/checkin/hear", files={"audio": ("s.wav", wav(29), "audio/wav")})
    assert r.status_code == 422 and "type it" in r.json()["error"]
    assert long.status_code == 422 and "28 seconds" in long.json()["error"]


def test_check_in_off_means_503(store):
    with api(store, feature_check_in=False) as a:
        assert a.call("POST", "/api/checkin", json=BODY).status_code == 503
