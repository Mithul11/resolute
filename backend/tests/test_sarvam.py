"""Sarvam client tests. All HTTP is faked with httpx.MockTransport; no real calls."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel

from resolute.config import Settings
from resolute.sarvam import (
    SarvamClient,
    SarvamFatalError,
    SarvamOutputError,
    SarvamTruncatedError,
    SarvamUnavailableError,
    strict_schema,
)


class Goal(BaseModel):
    title: str
    amount: int | None = None


def reply(content: str, finish_reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"role": "assistant", "content": content},
                           "finish_reason": finish_reason}]},
    )


def make_client(responses: list, seen: list | None = None, sleeps: list | None = None):
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def fake_sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    settings = Settings(sarvam_api_key="test-key")
    return SarvamClient(settings, transport=httpx.MockTransport(handler), sleep=fake_sleep)


def run(coro):
    return asyncio.run(coro)


async def _chat(client, **kw):
    async with client:
        return await client.chat([{"role": "user", "content": "hi"}], max_tokens=100, **kw)


def test_sends_key_header_model_and_max_tokens():
    seen = []
    result = run(_chat(make_client([reply("hello")], seen)))
    assert result.content == "hello"
    req = seen[0]
    assert req.headers["api-subscription-key"] == "test-key"
    assert req.url.path == "/v2/chat/completions"
    body = json.loads(req.content)
    assert body["model"] == "sarvam-105b"
    assert body["max_tokens"] == 100


def test_retries_429_and_503_with_2_then_4_seconds():
    sleeps = []
    client = make_client([httpx.Response(429), httpx.Response(503), reply("ok")], sleeps=sleeps)
    assert run(_chat(client)).content == "ok"
    assert sleeps == [2.0, 4.0]


def test_gives_up_after_two_retries():
    sleeps = []
    client = make_client([httpx.ReadTimeout("slow")] * 3, sleeps=sleeps)
    with pytest.raises(SarvamUnavailableError, match="3 tries"):
        run(_chat(client))
    assert sleeps == [2.0, 4.0]


@pytest.mark.parametrize("status", [401, 402, 403])
def test_bad_key_or_no_credits_stops_without_retry(status):
    seen, sleeps = [], []
    client = make_client([httpx.Response(status)], seen, sleeps)
    with pytest.raises(SarvamFatalError):
        run(_chat(client))
    assert len(seen) == 1 and sleeps == []


def test_length_raises_max_tokens_once_then_succeeds():
    seen = []
    client = make_client([reply("cut", "length"), reply("full")], seen)
    assert run(_chat(client)).content == "full"
    assert [json.loads(r.content)["max_tokens"] for r in seen] == [100, 200]


def test_length_twice_fails_clearly():
    client = make_client([reply("cut", "length"), reply("cut", "length")])
    with pytest.raises(SarvamTruncatedError):
        run(_chat(client))


async def _chat_json(client):
    async with client:
        return await client.chat_json([{"role": "user", "content": "goal"}], Goal, max_tokens=100)


def test_chat_json_validates_and_sends_strict_schema():
    seen = []
    goal = run(_chat_json(make_client([reply('{"title": "Laptop", "amount": 60000}')], seen)))
    assert goal == Goal(title="Laptop", amount=60000)
    fmt = json.loads(seen[0].content)["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    first = json.loads(seen[0].content)["messages"][0]
    assert first["role"] == "system" and '"title"' in first["content"]  # schema is in the prompt


def test_chat_json_retries_once_with_exact_error():
    seen = []
    client = make_client([reply('{"amount": 5}'), reply('{"title": "Laptop", "amount": null}')], seen)
    assert run(_chat_json(client)).title == "Laptop"
    retry_messages = json.loads(seen[1].content)["messages"]
    assert "title" in retry_messages[-1]["content"]  # the validation error names the field


def test_chat_json_fails_after_second_bad_output():
    client = make_client([reply("not json"), reply("still not json")])
    with pytest.raises(SarvamOutputError):
        run(_chat_json(client))


def test_strict_schema_closes_objects_and_requires_all_fields():
    schema = strict_schema(Goal)
    assert schema["additionalProperties"] is False
    assert sorted(schema["required"]) == ["amount", "title"]


def test_missing_key_fails_by_name_without_value():
    with pytest.raises(RuntimeError, match="SARVAM_API_KEY"):
        SarvamClient(Settings())
