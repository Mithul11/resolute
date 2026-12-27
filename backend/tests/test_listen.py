"""GET /api/goals/{id}/listen: the checked summary only, spoken once and then kept."""

from __future__ import annotations

import base64

from tests.test_api import Api, asking, done, start
from tests.test_prices_reminders import sarvam

MP3 = b"ID3 fake audio"
SPOKEN = {"audios": [base64.b64encode(MP3).decode()]}


def finished(api) -> str:
    gid = start(api).json()["id"]
    for kind in ("plan", "release"):
        api.wait(gid, asking(kind))
        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": True})
    api.wait(gid, done)
    return gid


def fake_with(*replies):
    fake = sarvam()
    fake.script["/text-to-speech"] = list(replies)
    return fake


def spoken(fake) -> list[str]:
    return [r for r in fake.requests if r.startswith("/text-to-speech")]


def test_the_summary_is_spoken_once_and_replays_are_free(store):
    fake = fake_with(SPOKEN)
    with Api(store, fake=fake) as api:
        gid = finished(api)
        for extra in ("", "?text=say+this+instead"):
            r = api.call("GET", f"/api/goals/{gid}/listen{extra}")
            assert r.status_code == 200 and r.content == MP3
            assert r.headers["content-type"] == "audio/mpeg"
    assert len(spoken(fake)) == 1
    assert "laptop takes 10 months" in spoken(fake)[0] and "say this" not in spoken(fake)[0]


def test_audio_is_kept_after_a_restart(store):
    first = Api(store, fake=fake_with(SPOKEN))
    with first as api:
        gid = finished(api)
        api.call("GET", f"/api/goals/{gid}/listen")
    with Api(store, saver=first.saver, fake=fake_with()) as api:  # no speech reply left to use
        assert api.call("GET", f"/api/goals/{gid}/listen").content == MP3


def test_nothing_is_spoken_before_the_run_is_done(store):
    fake = fake_with(SPOKEN)
    with Api(store, fake=fake) as api:
        gid = start(api).json()["id"]
        api.wait(gid, asking("plan"))
        assert api.call("GET", f"/api/goals/{gid}/listen").status_code == 409
        assert api.call("GET", "/api/goals/not-a-run/listen").status_code == 404
    assert not spoken(fake)


def test_a_failed_reading_says_so_and_can_be_tried_again(store):
    with Api(store, fake=fake_with({"audios": []}, SPOKEN)) as api:
        gid = finished(api)
        r = api.call("GET", f"/api/goals/{gid}/listen")
        assert r.status_code == 503 and "read it on the screen" in r.json()["error"]
        assert api.call("GET", f"/api/goals/{gid}/listen").content == MP3
