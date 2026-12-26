"""Async client for the Sarvam APIs: the 105B chat model, and one POST used by
saaras.py (speech to text), mayura.py (translate) and bulbul.py (text to speech).

Recovery rules (SRS section 8):
- Timeout, 429, 503: wait 2 s, then 4 s; at most 2 retries.
- 401, 403, 402: stop at once with a clear message; no retry.
- finish_reason "length": raise max_tokens once, then fail clearly.
- Invalid structured output: retry once with the exact validation error.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

T = TypeVar("T", bound=BaseModel)

RETRY_DELAYS_S = (2.0, 4.0)
RETRYABLE_STATUS = {429, 503}


class SarvamError(Exception):
    """Base error. Messages are safe to show to the user; they never hold the key."""


class SarvamFatalError(SarvamError):
    """Bad key or finished credits. The run must stop; retrying cannot help."""


class SarvamUnavailableError(SarvamError):
    """Still timing out or rate limited after every retry."""


class SarvamTruncatedError(SarvamError):
    """The reply hit max_tokens even after raising it once."""


class SarvamOutputError(SarvamError):
    """The reply was not valid JSON for the schema, even after one corrected retry."""


class ChatResult(BaseModel):
    content: str
    finish_reason: str | None
    usage: dict[str, Any] = {}


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic JSON schema adapted for strict mode.

    Strict structured output needs every object closed (additionalProperties
    false) and every property listed as required.
    """
    schema = copy.deepcopy(model.model_json_schema())

    def close(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for value in node.values():
                close(value)
        elif isinstance(node, list):
            for item in node:
                close(item)

    close(schema)
    return schema


class SarvamClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        settings.require("sarvam_api_key")
        self._settings = settings
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=settings.sarvam_base_url,
            headers={"api-subscription-key": settings.sarvam_api_key.get_secret_value()},
            timeout=httpx.Timeout(settings.http_timeout_s, connect=10.0),
            transport=transport,
        )

    async def __aenter__(self) -> SarvamClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def post(self, path: str, payload: dict[str, Any] | None = None, *,
                   files: dict[str, Any] | None = None, data: dict[str, str] | None = None) -> dict[str, Any]:
        """POST JSON, or a multipart form with files, with the same retry rules."""
        return await self._post(path, payload, files=files, data=data)

    async def get(self, path: str) -> dict[str, Any]:
        """GET with the same retry rules, such as a Document AI job's status."""
        return await self._post(path, None, method="GET")

    async def _post(self, path: str, payload: dict[str, Any] | None, *,
                    files: dict[str, Any] | None = None, data: dict[str, str] | None = None,
                    method: str = "POST") -> dict[str, Any]:
        """POST (or GET) with the retry rules. Returns the decoded JSON body."""
        attempts = len(RETRY_DELAYS_S) + 1
        last_problem = ""
        for attempt in range(attempts):
            try:
                if method == "GET":
                    response = await self._http.get(path)
                elif files is not None:
                    response = await self._http.post(path, files=files, data=data)
                else:
                    response = await self._http.post(path, json=payload)
            except httpx.TimeoutException:
                last_problem = "timed out"
            except httpx.TransportError as exc:
                last_problem = f"network error ({type(exc).__name__})"
            else:
                status = response.status_code
                if status == 402:
                    raise SarvamFatalError("Sarvam credits are finished (402). Stopping the run.")
                if status in (401, 403):
                    raise SarvamFatalError(f"Sarvam rejected the API key ({status}). Check SARVAM_API_KEY.")
                if status in RETRYABLE_STATUS:
                    last_problem = f"HTTP {status}"
                elif status >= 400:
                    raise SarvamError(f"Sarvam returned HTTP {status}: {response.text[:300]}")
                else:
                    try:
                        return response.json()
                    except json.JSONDecodeError as exc:
                        raise SarvamError("Sarvam returned a body that is not JSON.") from exc
            if attempt < len(RETRY_DELAYS_S):
                await self._sleep(RETRY_DELAYS_S[attempt])
        raise SarvamUnavailableError(f"Sarvam still failing after {attempts} tries: {last_problem}.")

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        response_format: dict[str, Any] | None = None,
        temperature: float = 0.2,
        model_name: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> ChatResult:
        """One chat completion. Raises max_tokens once if the reply was cut off.

        `model_name` picks another Token Factory model; `extra` adds documented
        top-level fields such as `reasoning_effort`.
        """
        tokens = max_tokens
        for raised in (False, True):
            payload: dict[str, Any] = {
                "model": model_name or self._settings.sarvam_model,
                "messages": messages,
                "max_tokens": tokens,
                "temperature": temperature,
                **(extra or {}),
            }
            if response_format is not None:
                payload["response_format"] = response_format
            body = await self._post("/v2/chat/completions", payload)
            try:
                choice = body["choices"][0]
                content = choice["message"].get("content") or ""
            except (KeyError, IndexError, TypeError, AttributeError) as exc:
                raise SarvamError("Sarvam reply had no choices[0].message.") from exc
            result = ChatResult(
                content=content,
                finish_reason=choice.get("finish_reason"),
                usage=body.get("usage") or {},
            )
            if result.finish_reason != "length":
                return result
            if raised:
                break
            tokens *= 2
        raise SarvamTruncatedError(
            f"Sarvam reply was cut off at max_tokens={tokens}, even after raising it once."
        )

    async def chat_json(
        self,
        messages: list[dict[str, str]],
        model: type[T],
        *,
        max_tokens: int,
        schema_name: str | None = None,
        model_name: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> T:
        """Structured output validated by Pydantic. One corrected retry on bad output."""
        schema = strict_schema(model)
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema_name or model.__name__, "schema": schema, "strict": True},
        }
        # In strict mode the model does no reasoning and does not seem to read the
        # schema's meaning (tested 25 Dec: it filled fields with "..."). So the
        # schema is always stated in the prompt too.
        schema_note = {
            "role": "system",
            "content": "Reply with only a JSON object that matches this JSON schema:\n"
            + json.dumps(schema, ensure_ascii=False),
        }
        convo = [schema_note, *messages]
        for retried in (False, True):
            result = await self.chat(convo, max_tokens=max_tokens, response_format=response_format,
                                     model_name=model_name, extra=extra)
            try:
                return model.model_validate_json(result.content)
            except ValidationError as exc:
                error = str(exc)
            if retried:
                break
            convo = convo + [
                {"role": "assistant", "content": result.content},
                {
                    "role": "user",
                    "content": "Your reply did not match the required JSON schema. "
                    f"Exact error:\n{error}\nReply again with only valid JSON.",
                },
            ]
        raise SarvamOutputError(f"Sarvam output failed validation twice: {error[:500]}")
