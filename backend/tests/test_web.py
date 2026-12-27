"""Hosting: the built site on the API's origin, and addresses a visitor can't fake."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.api import create_app
from app.config import Settings
from tests.test_api import FORM, no_sleep, settings
from tests.test_prices_reminders import NOW, FakeTavily, sarvam


@pytest.fixture
def dist(tmp_path):
    site = tmp_path / "dist"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<title>Resolute</title>", encoding="utf-8")
    (site / "assets" / "index-abc.js").write_text("1", encoding="utf-8")
    return site


def client(store, dist=None, **limits) -> TestClient:
    return TestClient(create_app(settings=settings(**limits), store=store, saver=InMemorySaver(),
                                 llm=sarvam().client(), search=FakeTavily().client(), sleep=no_sleep,
                                 now=lambda: NOW, web=dist))


def test_the_site_and_the_api_share_one_address(store, dist):
    with client(store, dist) as c:
        page = c.get("/")
        assert page.status_code == 200 and "Resolute" in page.text
        assert page.headers["cache-control"] == "no-cache"
        assert "immutable" in c.get("/assets/index-abc.js").headers["cache-control"]
        assert c.get("/api/health").json() == {"ok": True}


def test_unknown_paths_and_files_outside_the_site_are_not_served(store, dist):
    (dist.parent / "secret.txt").write_text("SECRET", encoding="utf-8")
    with client(store, dist) as c:
        for path in ("/api/nothing", "/.env", "/..%2fsecret.txt", "/%2e%2e/secret.txt"):
            r = c.get(path)
            assert r.status_code == 404 and "SECRET" not in r.text
        missing = c.get("/assets/gone.js")
        assert missing.status_code == 404 and "immutable" not in missing.headers.get("cache-control", "")


def test_without_a_build_the_api_still_runs(store, tmp_path):
    with client(store, tmp_path) as c:
        assert c.get("/").status_code == 404
        assert c.get("/api/health").status_code == 200


def statuses(c, *headers) -> list[int]:
    out = []
    for h in headers:
        c.cookies.clear()
        out.append(c.post("/api/goals", data=FORM, headers=h).status_code)
    return out


def test_a_faked_forwarded_address_does_not_get_round_the_network_limit(store):
    with client(store, network_daily_limit=1, trust_proxy=True) as c:
        assert statuses(c, {"cf-connecting-ip": "203.0.113.1", "x-forwarded-for": "1.1.1.1, 10.0.0.1"},
                        {"cf-connecting-ip": "203.0.113.1", "x-forwarded-for": "2.2.2.2, 10.0.0.1"},
                        {"cf-connecting-ip": "203.0.113.2"}) == [201, 429, 201]


def test_without_cloudflare_only_the_last_forwarded_address_counts(store):
    with client(store, network_daily_limit=1, trust_proxy=True) as c:
        assert statuses(c, {"x-forwarded-for": "1.1.1.1, 203.0.113.1"},
                        {"x-forwarded-for": "2.2.2.2, 203.0.113.1"}) == [201, 429]


def test_vercels_forwarded_address_counts_only_with_the_shared_secret(store):
    """Render sees Vercel's own address, so the visitor's comes from X-Forwarded-For."""
    def via(visitor, secret):
        return {"cf-connecting-ip": "198.51.100.9", "x-forwarded-for": f"{visitor}, 198.51.100.9",
                "x-origin-secret": secret}
    with client(store, network_daily_limit=1, trust_proxy=True, origin_secret="ORIGIN") as c:
        assert statuses(c, via("203.0.113.1", "ORIGIN"), via("203.0.113.1", "ORIGIN"),
                        via("203.0.113.2", "ORIGIN")) == [201, 429, 201]
        # without the right secret the claimed address is ignored: both count as 198.51.100.9
        assert statuses(c, via("203.0.113.3", "wrong"), via("203.0.113.4", "$ORIGIN_SECRET")) == [201, 429]


def test_no_secret_set_means_no_secret_is_accepted(store):
    with client(store, network_daily_limit=1, trust_proxy=True) as c:
        assert statuses(c, {"cf-connecting-ip": "198.51.100.9", "x-forwarded-for": "1.1.1.1", "x-origin-secret": ""},
                        {"cf-connecting-ip": "198.51.100.9", "x-forwarded-for": "2.2.2.2"}) == [201, 429]


def test_no_api_reply_may_be_cached(store):
    with client(store) as c:
        assert c.get("/api/features").headers["cache-control"] == "no-store"


def test_proxy_headers_are_ignored_unless_trusted(store):
    with client(store, network_daily_limit=1) as c:
        assert statuses(c, {"cf-connecting-ip": "203.0.113.1"}, {"cf-connecting-ip": "203.0.113.2"}) == [201, 429]


def test_the_daily_limits_are_5_60_and_150():
    s = Settings()
    assert (s.visitor_daily_limit, s.network_daily_limit, s.app_daily_limit) == (5, 60, 150)
