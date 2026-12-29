"""Look it up: code checks each note's link and numbers; only the step is sent; limits and failures."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import pytest

from app.config import Settings
from app.research import AGENT_NAME, AGENT_SETTINGS, Researcher, ResearchError, checked
from tests.test_api import KEYS, Api

PAGE = "https://mnre.gov.in/stats.pdf"
OUTPUT = [{"role": "assistant", "parts": [
    {"type": "dynamic-tool", "toolName": "web_search", "input": {"query": "renewable share India"},
     "output": {"results": [{"title": "Statistics 2024-25", "url": PAGE,
                             "highlights": ["Renewables gave 22.13% of 1,824.12 BU in 2024-25."]}]}}]}]
GOOD = {"text": "Renewables gave 22.13% of India's power in 2024-25.", "url": PAGE}


class FakeAgents:
    """Stands in for the Managed Agents SDK."""

    def __init__(self, notes, status="completed", existing=(), broken=False):
        self.notes, self.status, self.existing, self.broken = notes, status, list(existing), broken
        self.made, self.sent, self.deleted_sessions, self.deleted_agents = [], [], 0, []
        self.agents = self

    def list(self):
        return self.existing

    def get(self, _):
        return self._agent()

    def create(self, **kw):
        self.made.append(kw)
        return self._agent()

    def delete(self, agent_id):
        self.deleted_agents.append(agent_id)

    def _agent(self):
        def save(note):
            if self.broken:
                raise RuntimeError("SECRET-SARVAM-KEY in an SDK message")
        return NS(id="a1", versions=NS(save=save), deploy=lambda: None, sessions=NS(create=self._session))

    def _session(self):
        def turn(input, max_wait):
            self.sent.append(input)
            return NS(id="t1", status=self.status)

        def delete():
            self.deleted_sessions += 1
        return NS(turns=NS(create=turn, get=lambda _: NS(
            structured_output={"notes": self.notes}, output=[NS(model_dump=lambda **_: m) for m in OUTPUT])),
            delete=delete)


def look(fake, task="Project report", step="Look up the renewable share"):
    return asyncio.run(Researcher(Settings(sarvam_api_key="SECRET-SARVAM-KEY"), fake).look_up(task, step))


def test_a_good_note_is_kept_with_its_page():
    fake = FakeAgents([GOOD])
    r = look(fake)
    assert [n.site for n in r.notes] == ["mnre.gov.in"] and r.dropped == 0
    assert r.searches == ["renewable share India"]
    assert fake.deleted_sessions == 1


@pytest.mark.parametrize("bad", [
    {"text": "Renewables gave 45% of India's power.", "url": PAGE},          # number not on the page
    {"text": "Renewables gave 22.13% of the power.", "url": "https://made.up/x"},  # link not found
    {"text": "...", "url": PAGE},
    {"text": None, "url": PAGE},
    "not a note",
])
def test_code_drops_a_note_it_cannot_confirm(bad):
    r = checked({"notes": [bad, GOOD]}, OUTPUT)
    assert len(r.notes) == 1 and r.dropped == 1


def test_numbers_match_with_or_without_commas_and_cite_marks_go():
    r = checked({"notes": [{"text": "India made 1824.12 BU in all. [cite:ab12]", "url": PAGE}]}, OUTPUT)
    assert r.notes[0].text == "India made 1824.12 BU in all."


def test_a_link_that_is_not_a_web_address_is_dropped():
    page = {"title": "x", "url": "javascript:alert(1)", "highlights": ["Some page text"]}
    out = [{"parts": [{"toolName": "web_search", "input": {}, "output": {"results": [page]}}]}]
    assert checked({"notes": [{"text": "Some page text here", "url": page["url"]}]}, out).notes == []


def test_only_the_step_is_sent_without_personal_numbers():
    fake = FakeAgents([GOOD])
    look(fake, "Pay 9876543210", "Look up fees for someone@okaxis")
    assert "9876543210" not in fake.sent[0] and "someone@okaxis" not in fake.sent[0]


def test_the_agent_has_web_search_only_and_is_reused():
    fake = FakeAgents([GOOD])
    look(fake)
    tools = fake.made[0]["settings"]["builtin_tools"]
    assert [t for t, on in tools.items() if on] == ["web_search"]
    assert AGENT_SETTINGS["limits"]["max_tool_calls_per_turn"] == 2
    again = FakeAgents([GOOD], existing=[NS(id="a1", name=AGENT_NAME)])
    look(again)
    assert again.made == []


@pytest.mark.parametrize("fake", [
    FakeAgents([GOOD], status="failed"), FakeAgents([]), FakeAgents([GOOD], broken=True)])
def test_failures_are_plain_messages(fake):
    with pytest.raises(ResearchError) as e:
        look(fake)
    assert "SECRET" not in str(e.value)
    assert fake.deleted_agents == (["a1"] if fake.broken else [])


def body():
    return {"task": "Project report", "step": "Look up the renewable share"}


def api(store, fake, **limits):
    return Api(store, researcher=Researcher(Settings(sarvam_api_key="SECRET-SARVAM-KEY"), fake), **limits)


def test_over_http_with_its_own_daily_limit(store):
    with api(store, FakeAgents([GOOD])) as a:
        assert a.call("GET", "/api/features").json()["features"]["research"] is True
        first = a.call("POST", "/api/research", json=body())
        second = a.call("POST", "/api/research", json=body())
    assert first.status_code == 200 and first.json()["notes"][0]["url"] == PAGE
    assert second.status_code == 429 and "used today's look-up" in second.json()["error"]
    assert not any(k.encode() in b for b in a.bodies for k in KEYS)


def test_it_can_be_turned_off_and_a_failure_is_502(store):
    with api(store, FakeAgents([GOOD]), feature_research=False) as a:
        assert a.call("POST", "/api/research", json=body()).status_code == 503
    with api(store, FakeAgents([])) as a:
        r = a.call("POST", "/api/research", json=body())
    assert r.status_code == 502 and "No note passed" in r.json()["error"]
