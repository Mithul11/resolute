"""Prove the keys work: one real call each to Sarvam 105B and Tavily.

Run from backend/:  uv run python scripts/smoke.py
Prints replies only, never keys.
"""

from __future__ import annotations

import asyncio
import sys

import httpx
from pydantic import BaseModel

from resolute.config import get_settings
from resolute.sarvam import SarvamClient, SarvamError


class SmokeReply(BaseModel):
    greeting: str
    language: str


async def smoke_sarvam() -> bool:
    print("== Sarvam 105B (structured JSON)")
    try:
        async with SarvamClient(get_settings()) as client:
            result = await client.chat_json(
                [
                    {"role": "system", "content": "Reply only with JSON matching the schema."},
                    {"role": "user", "content": "Say a one-line New Year greeting in Hindi. "
                                                "Set language to the language you used."},
                ],
                SmokeReply,
                max_tokens=2000,
            )
    except (SarvamError, RuntimeError) as exc:
        print(f"FAILED: {exc}")
        return False
    print(f"OK: {result.model_dump_json()}")
    return True


async def smoke_tavily() -> bool:
    print("== Tavily search")
    settings = get_settings()
    key = settings.tavily_api_key.get_secret_value()
    if not key:
        print("SKIPPED: TAVILY_API_KEY is empty in .env (needed from step 5).")
        return True
    try:
        async with httpx.AsyncClient(base_url=settings.tavily_base_url, timeout=30.0) as http:
            response = await http.post(
                "/search",
                headers={"Authorization": f"Bearer {key}"},
                json={"query": "laptop price India", "max_results": 3},
            )
    except httpx.HTTPError as exc:
        print(f"FAILED: {type(exc).__name__}")
        return False
    if response.status_code != 200:
        print(f"FAILED: HTTP {response.status_code}: {response.text[:200]}")
        return False
    results = response.json().get("results", [])
    print(f"OK: {len(results)} results")
    for item in results:
        print(f"  - {item.get('title', '')[:70]}  {item.get('url', '')}")
    return bool(results)


async def main() -> int:
    ok_sarvam = await smoke_sarvam()
    ok_tavily = await smoke_tavily()
    return 0 if ok_sarvam and ok_tavily else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
