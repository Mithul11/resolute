"""The web API, end to end with fakes: a full run, limits, uploads, access and restarts."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import app.api as api_mod
from app.api import create_app
from app.config import Settings
from app.limits import usage
from tests.test_prices_reminders import NOW, FakeTavily, sarvam

KEYS = ("SECRET-SARVAM-KEY", "SECRET-TAVILY-KEY", "SECRET-SESSION", "test-key")
GOAL_TEXT = "I want a ₹60,000 laptop"
FORM = {"goal": GOAL_TEXT, "use_sample": "true", "cuts": json.dumps({"Food delivery": 2500}),
        "unused": "CINEBOX,GYMPASS"}


def settings(**limits) -> Settings:
    return Settings(sarvam_api_key="SECRET-SARVAM-KEY", tavily_api_key="SECRET-TAVILY-KEY",
                    session_secret="SECRET-SESSION", **limits)


async def no_sleep(_):
    return None


class Api:
    """A test client that keeps every response body, to prove no key ever leaves."""

    def __init__(self, store, saver=None, fake=None, researcher=None, **limits):
        self.saver = saver or InMemorySaver()
        self.fake = fake or sarvam()
        app = create_app(settings=settings(**limits), store=store, saver=self.saver,
                         llm=self.fake.client(), search=FakeTavily().client(), sleep=no_sleep,
                         now=lambda: NOW, researcher=researcher)
        self.client = TestClient(app)
        self.bodies: list[bytes] = []

    def __enter__(self):
        self.client.__enter__()
        return self

    def __exit__(self, *exc):
        self.client.__exit__(*exc)

    def call(self, method, url, **kw):
        r = self.client.request(method, url, **kw)
        self.bodies.append(r.content + str(r.headers).encode())
        return r

    def wait(self, gid, until, timeout=15.0):
        end = time.monotonic() + timeout
        v = {}
        while time.monotonic() < end:
            v = self.call("GET", f"/api/goals/{gid}").json()
            if not v["busy"] and until(v):
                return v
            time.sleep(0.05)
        raise AssertionError(f"run {gid} never reached the expected state: {v.get('status')}")


def asking(kind):
    return lambda v: bool(v["awaiting"]) and v["awaiting"].get("kind", "plan") == kind


def done(v):
    return v["status"] not in ("running", "awaiting_approval")


def start(api, form=FORM, **kw):
    return api.call("POST", "/api/goals", data=form, **kw)


# ---------- the full laptop run ----------

def test_a_full_run_through_the_api(store):
    with Api(store) as api:
        r = start(api)
        assert r.status_code == 201
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie
        gid = r.json()["id"]
        assert len(gid) == 36

        v = api.wait(gid, asking("plan"))
        assert v["status"] == "awaiting_approval" and v["awaiting"]["made_by"]
        assert api.call("POST", f"/api/goals/{gid}/reply", json={"approve": True}).json() == {"ok": True}

        v = api.wait(gid, asking("release"))  # the futures are verified, so Result can open here
        futures, waiting = v["result"]["futures"], v["result"]["waiting"]
        assert futures["cut_spending"]["months"] == 7 and futures["change_nothing"]["months"] == 10
        three = waiting["options"][1]
        assert (three["delay_months"], three["avoidable_spending"]) == (3, "9000")
        assert v["result"]["prices"]["shown"][0]["price"] == "59990"
        assert v["message"] is None and v["result"]["reminders"]["file"] is None

        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": True})
        v = api.wait(gid, done)
        assert v["status"] == "done"
        assert v["message"].startswith("If you change nothing, the laptop takes 10 months")
        assert {t["status"] for t in v["tasks"]} == {"verified"}
        assert all(c["passed"] for t in v["tasks"] for c in t["checks"])
        assert "transactions" not in json.dumps(v)

        f = api.call("GET", v["result"]["reminders"]["file"])
        assert f.status_code == 200 and f.headers["content-type"].startswith("text/calendar")
        assert f.content.startswith(b"BEGIN:VCALENDAR")

        with api.client.stream("GET", f"/api/goals/{gid}/events") as s:
            text = "".join(s.iter_text())
        types = [json.loads(line[6:])["type"] for line in text.splitlines() if line.startswith("data: {")]
        assert types[0] == "goal_understood" and types[-1] == "run_finished"
        assert "event: end" in text and types.count("task_verified") == 4

    every = b"\n".join(api.bodies)
    for key in KEYS:
        assert key.encode() not in every, key


def usage_rows(store) -> list[dict]:
    with store.engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(usage.select())]


def ids_in(text: str) -> list[int]:
    return [int(line[4:]) for line in text.splitlines() if line.startswith("id: ")]


def test_the_stream_replays_only_events_after_last_event_id(store):
    with Api(store) as api:
        gid = start(api).json()["id"]
        api.wait(gid, asking("plan"))
        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": False})
        api.wait(gid, done)
        with api.client.stream("GET", f"/api/goals/{gid}/events") as s:
            ids = ids_in("".join(s.iter_text()))
        with api.client.stream("GET", f"/api/goals/{gid}/events",
                               headers={"Last-Event-ID": str(ids[1])}) as s:
            again = ids_in("".join(s.iter_text()))
        assert len(ids) > 3 and again == ids[2:]


# ---------- access: only through the long random id ----------

UNKNOWN = "00000000-0000-4000-8000-000000000000"


@pytest.mark.parametrize("path", ["/api/goals/123", f"/api/goals/{UNKNOWN}",
                                  f"/api/goals/{UNKNOWN}/events", f"/api/goals/{UNKNOWN}/files/x.ics"])
def test_unknown_runs_are_not_found(store, path):
    with Api(store) as api:
        assert api.call("GET", path).status_code == 404


def test_there_is_no_list_of_runs_and_no_docs(store):
    with Api(store) as api:
        assert api.call("GET", "/api/goals").status_code in (404, 405)
        assert api.call("GET", "/docs").status_code == 404
        assert api.call("GET", "/api/health").headers["referrer-policy"] == "no-referrer"


def test_a_file_is_not_served_before_it_is_released(store):
    with Api(store) as api:
        gid = start(api).json()["id"]
        api.wait(gid, asking("plan"))
        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": True})
        api.wait(gid, asking("release"))
        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": False})
        v = api.wait(gid, done)
        assert v["result"]["reminders"]["release"] == "rejected" and v["result"]["reminders"]["file"] is None
        assert api.call("GET", f"/api/goals/{gid}/files/resolute-savings-plan.ics").status_code == 404


# ---------- replies ----------

def test_replies_are_checked(store):
    with Api(store) as api:
        gid = start(api).json()["id"]
        api.wait(gid, asking("plan"))
        assert api.call("POST", f"/api/goals/{gid}/reply", json={"price": "50000"}).status_code == 400
        assert api.call("POST", f"/api/goals/{gid}/reply", json={"approve": "yes"}).status_code == 400
        api.call("POST", f"/api/goals/{gid}/reply", json={"approve": False})
        api.wait(gid, done)
        assert api.call("POST", f"/api/goals/{gid}/reply", json={"approve": True}).status_code == 409


# ---------- limits ----------

def test_the_visitor_limit_points_to_the_saved_run(store):
    with Api(store, visitor_daily_limit=1) as api:
        assert start(api).status_code == 201
        r = start(api)
        assert r.status_code == 429
        assert "You've started 1 goals today" in r.json()["error"]
        assert r.json()["saved_run"] == "/api/saved-run"


def test_the_network_limit_counts_new_cookies_from_one_address(store):
    with Api(store, network_daily_limit=2) as api:
        for _ in range(2):
            api.client.cookies.clear()
            assert start(api).status_code == 201
        api.client.cookies.clear()
        assert "from your network" in start(api).json()["error"]


def test_the_app_limit(store):
    with Api(store, app_daily_limit=1) as api:
        assert start(api).status_code == 201
        api.client.cookies.clear()
        assert "Resolute has reached its limit of 1" in start(api).json()["error"]


def test_a_refused_goal_is_not_counted_against_the_limit(store):
    with Api(store, visitor_daily_limit=1) as api:
        assert start(api, {**FORM, "cuts": json.dumps({"Rent": 100})}).status_code == 400
        assert start(api).status_code == 201


def test_the_network_address_is_stored_only_as_a_hash(store):
    with Api(store) as api:
        start(api)
        keys = [r["key"] for r in usage_rows(store)]
        assert "app" in keys and not any("testclient" in k for k in keys)


def test_saved_run_is_labelled_saved(store, tmp_path, monkeypatch):
    with Api(store) as api:
        monkeypatch.setattr(api_mod, "SAVED_RUN", tmp_path / "none.json")
        assert api.call("GET", "/api/saved-run").status_code == 404
        path = tmp_path / "saved.json"
        path.write_text(json.dumps({"label": "Saved run", "view": {}}), encoding="utf-8")
        monkeypatch.setattr(api_mod, "SAVED_RUN", path)
        assert api.call("GET", "/api/saved-run").json()["saved"] is True


# ---------- uploads: checked, and never stored ----------

def test_the_sample_preview_offers_cuts(store):
    with Api(store) as api:
        p = api.call("GET", "/api/sample").json()
        assert p["monthly_surplus"] == "6000"
        assert "Food delivery" in {c["category"] for c in p["cuts"]}
        assert [s["merchant"] for s in p["subscriptions"]] == ["CINEBOX", "GYMPASS"]


def test_an_uploaded_statement_is_previewed_and_never_stored(store, sample_bytes):
    upload = {"file": ("mine.csv", sample_bytes, "text/csv")}
    with Api(store) as api:
        r = api.call("POST", "/api/statements", files=upload)
        assert r.status_code == 200 and r.json()["monthly_surplus"] == "6000"
        form = {k: v for k, v in FORM.items() if k != "use_sample"}
        gid = start(api, form, files=upload).json()["id"]
        api.wait(gid, asking("plan"))
    raw_lines = [line for line in sample_bytes.decode().splitlines()[1:] if line.strip()]
    stored = json.dumps({t: store.rows(t) for t in ("sessions", "goals", "tasks", "events", "approvals")}
                        | {"usage": usage_rows(store)}, default=str)
    assert not any(line in stored for line in raw_lines)


NO_SAMPLE = {k: v for k, v in FORM.items() if k != "use_sample"}


@pytest.mark.parametrize("files, form, status, message", [
    ({"file": ("s.txt", b"date,description,debit,credit\n", "text/plain")}, NO_SAMPLE, 400, "CSV"),
    ({"file": ("s.csv", b"a" * (2 * 1024 * 1024 + 1), "text/csv")}, NO_SAMPLE, 413, "2 MB"),
    ({"file": ("s.csv", b"x", "text/csv")}, FORM, 400, "Attach a CSV, or"),
    (None, NO_SAMPLE, 400, "Attach a CSV, or"),
    (None, {**FORM, "goal": "x" * 301}, 400, "1 to 300"),
    (None, {**FORM, "cuts": json.dumps({"Rent": 100})}, 400, "Rent can't be cut"),
    (None, {**FORM, "cuts": json.dumps({"Food delivery": 999999})}, 400, "(70%)"),
    (None, {**FORM, "cuts": "not json"}, 400, "Cuts must look like"),
    (None, {**FORM, "unused": "NETFLIX"}, 400, "No subscription called NETFLIX"),
])
def test_bad_requests_are_refused_with_a_reason(store, files, form, status, message):
    with Api(store) as api:
        r = start(api, form, files=files) if files else start(api, form)
        assert r.status_code == status and message in r.json()["error"]
    assert store.rows("goals") == []


# ---------- restart: the run continues from the database ----------

def test_a_paused_run_continues_on_a_restarted_server(store):
    saver = InMemorySaver()  # stands in for the Postgres checkpointer, which outlives the process
    fake = sarvam()
    with Api(store, saver=saver, fake=fake) as first:
        gid = start(first).json()["id"]
        first.wait(gid, asking("plan"))
    with Api(store, saver=saver, fake=fake) as second:  # a new app: only the database carries over
        v = second.call("GET", f"/api/goals/{gid}").json()
        assert v["status"] == "awaiting_approval" and v["awaiting"]["made_by"]
        second.call("POST", f"/api/goals/{gid}/reply", json={"approve": True})
        second.wait(gid, asking("release"))
        second.call("POST", f"/api/goals/{gid}/reply", json={"approve": True})
        assert second.wait(gid, done)["status"] == "done"
