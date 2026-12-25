"""Save one real Tavily reply as a test fixture, so tests use real page text for free.

Run from backend/:  uv run python scripts/save_tavily_fixture.py
Spends one Tavily credit. The key is sent only in the header, never saved:
the script refuses to write if the key appears anywhere in the reply.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

from resolute.config import get_settings
from resolute.search import search_body

QUERY = "laptop under 60000 price in India"
OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "tavily_laptop.json"
MAX_RAW = 40_000  # characters of raw page text kept per result, to keep the repo small


def main() -> int:
    settings = get_settings()
    key = settings.tavily_api_key.get_secret_value()
    if not key:
        print("TAVILY_API_KEY is empty in .env.")
        return 1
    body = search_body(QUERY)
    response = httpx.post(f"{settings.tavily_base_url}/search", json=body, timeout=60.0,
                          headers={"Authorization": f"Bearer {key}"})
    if response.status_code != 200:
        print(f"Tavily returned HTTP {response.status_code}.")
        return 1
    reply = response.json()
    for result in reply.get("results", []):
        if result.get("raw_content"):
            result["raw_content"] = result["raw_content"][:MAX_RAW]
    reply.pop("request_id", None)
    fixture = {"_request": body, "_note": f"Real Tavily reply; raw_content cut to {MAX_RAW} chars.",
               "reply": reply}
    text = json.dumps(fixture, ensure_ascii=False, indent=1)
    if key in text:
        print("The reply contains the API key; not saved.")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"Saved {len(reply.get('results', []))} results ({len(text):,} characters) to {OUT.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
