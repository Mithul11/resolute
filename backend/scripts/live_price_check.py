"""Run the real CLI once, live, and save what Tavily and Sarvam really sent back.

Run from backend/ with the same arguments as resolute.cli, for example:
    uv run python scripts/live_price_check.py "I want a ₹60,000 laptop" ../samples/statement.csv \
        --cut "Food delivery=2500" --unused "CINEBOX,GYMPASS"

Answers: plan y, calendar release n (no file is written), price question Enter.
Saves tests/fixtures/tavily_live.json and tests/fixtures/sarvam_live_pointers.json.
Only reply bodies (and the pointer request's messages) are saved, never headers;
the script refuses to write a file if any key from .env appears in it.
Set LIVE_DUMP to a path outside the repo to also keep every Sarvam call there.
Spends Tavily and Sarvam credits.
"""

from __future__ import annotations

import builtins
import json
import os
import sys
from pathlib import Path

import httpx

from resolute import cli
from resolute.config import load_settings
from resolute.persistence import run_async
from resolute.sarvam import SarvamClient
from resolute.search import TavilyClient

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
ANSWERS = {"Approve this plan? [y/N]": "y", "Release this calendar file? [y/N]": "n"}
seen: dict = {"tavily": None, "query": None, "sarvam": []}


class Recording(httpx.AsyncHTTPTransport):
    """Keeps request and reply bodies of Sarvam calls. Headers (the key) are not kept."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await super().handle_async_request(request)
        body = await response.aread()
        sent = json.loads(request.content)
        seen["sarvam"].append({"schema": sent["response_format"]["json_schema"]["name"],
                               "messages": sent["messages"], "status": response.status_code,
                               "reply": json.loads(body) if body else None})
        return httpx.Response(response.status_code, headers=response.headers, content=body)


real_search = TavilyClient.search


async def recording_search(self, query, *, broken=False):
    seen["query"] = query
    reply = await real_search(self, query, broken=broken)
    seen["tavily"] = reply
    return reply


def answer(prompt=""):
    reply = next((v for k, v in ANSWERS.items() if prompt.strip().endswith(k)), "")
    print(f"{prompt}{reply}   <- answered by live_price_check.py")
    return reply


def save(name: str, data: dict, keys: list[str]) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if any(k and k in text for k in keys):
        print(f"Refusing to write {name}: a key appears in it.")
        return
    (FIXTURES / name).write_text(text, encoding="utf-8")
    print(f"Saved tests/fixtures/{name} ({len(text):,} characters)")


def main() -> int:
    settings = load_settings()
    TavilyClient.search = recording_search
    cli.SarvamClient = lambda s: SarvamClient(s, transport=Recording())
    builtins.input = answer
    code = run_async(cli.main(sys.argv[1:]))
    keys = [settings.tavily_api_key.get_secret_value(), settings.sarvam_api_key.get_secret_value()]
    if seen["tavily"] is not None:
        reply = {k: v for k, v in seen["tavily"].items() if k != "request_id"}
        save("tavily_live.json", {"_request": {"query": seen["query"]},
                                  "_note": "Live reply from the step 5a check, request_id removed.",
                                  "reply": reply}, keys)
    if dump := os.environ.get("LIVE_DUMP"):  # optional: every Sarvam call, for debugging
        Path(dump).write_text(json.dumps(seen["sarvam"], ensure_ascii=False, indent=1), encoding="utf-8")
    pointers = [c for c in seen["sarvam"] if c["schema"] == "PricePointers"]
    if pointers:
        save("sarvam_live_pointers.json", {"_note": "Live sarvam-105b PricePointers call: request "
                                           "messages and reply body, no headers.",
                                           "calls": pointers}, keys)
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
