"""Run the sample laptop goal through a running API server, over HTTP only.

Run from backend/ with the server running (uv run python -m app.server):
    uv run python scripts/api_live_run.py [http://127.0.0.1:8000] [--save]

Prints each event as it arrives on the live stream, approves the plan and the
calendar file, then prints the result. With --save, writes the finished run to
app/data/saved_run.json: the run "Try the sample" shows, labelled as saved, when a
daily limit is reached. Refuses to save if a key from .env is in it. Prints no key.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import load_settings  # noqa: E402

FORM = {"goal": "I want a ₹60,000 laptop", "use_sample": "true",
        "cuts": json.dumps({"Food delivery": 2500}), "unused": "CINEBOX,GYMPASS"}
SAVED = Path(__file__).resolve().parents[1] / "app" / "data" / "saved_run.json"


def stream(base: str, gid: str, out: list, t0: float) -> None:
    with httpx.stream("GET", f"{base}/api/goals/{gid}/events", timeout=None) as r:
        for line in r.iter_lines():
            if line.startswith("data: {"):
                e = json.loads(line[6:])
                out.append(e)
                brief = json.dumps(e["data"], ensure_ascii=False)
                print(f"  [{time.monotonic() - t0:5.1f} s] {e['type']}: {brief[:150]}", flush=True)
            elif line.startswith("event: end"):
                return


def wait(c: httpx.Client, gid: str, until) -> dict:
    while True:
        v = c.get(f"/api/goals/{gid}").json()
        if not v["busy"] and until(v):
            return v
        time.sleep(0.3)


def main(base: str, save: bool) -> int:
    t0 = time.monotonic()
    events: list = []
    with httpx.Client(base_url=base, timeout=60) as c:
        print("health:", c.get("/api/health").json())
        r = c.post("/api/goals", data=FORM)
        print(f"POST /api/goals -> {r.status_code} {r.json()}")
        if r.status_code != 201:
            return 1
        gid = r.json()["id"]
        reader = threading.Thread(target=stream, args=(base, gid, events, t0), daemon=True)
        reader.start()
        for _ in ("plan", "release"):
            v = wait(c, gid, lambda v: v["awaiting"] or v["status"] not in ("running", "awaiting_approval"))
            if not v["awaiting"]:
                break
            asked = v["awaiting"].get("kind", "plan")
            if asked == "release":
                w = v["result"]["waiting"]["options"][1]
                print(f"\n  Result screen can open now: 3-month wait -> finish {w['start_later_finish']}, "
                      f"avoidable spending Rs {w['avoidable_spending']}")
            print(f"\n  >>> the run asks: {asked}. Replying approve=true\n")
            c.post(f"/api/goals/{gid}/reply", json={"approve": True})
        v = wait(c, gid, lambda v: v["status"] not in ("running", "awaiting_approval"))
        reader.join(timeout=10)
        print(f"\nStatus: {v['status']}   total time {time.monotonic() - t0:.1f} s\n")
        print(v["message"])
        for t in v["tasks"]:
            print(f"\n{t['id']} {t['tool']}: {t['status']} (attempt {t['attempt']}); "
                  f"checks passed {sum(ch['passed'] for ch in t['checks'])}/{len(t['checks'])}")
        f = (v["result"].get("reminders") or {}).get("file")
        if f:
            d = c.get(f)
            print(f"\nGET {f} -> {d.status_code} {d.headers['content-type']}, {len(d.content)} bytes")
    if save:
        saved = {"label": "Saved run: a real run kept for when today's limit is reached. Not live.",
                 "saved_at": datetime.now(UTC).isoformat(timespec="seconds"), "view": v, "events": events}
        text = json.dumps(saved, ensure_ascii=False, indent=1)
        s = load_settings()
        for secret in (s.sarvam_api_key, s.tavily_api_key, s.session_secret):
            value = secret.get_secret_value()
            if value and value in text:
                print("Not saved: a key from .env is in the run.")
                return 1
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(text, encoding="utf-8")
        print(f"\nSaved the run to {SAVED.relative_to(SAVED.parents[2])}")
    return 0 if v["status"] == "done" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if a != "--save"]
    sys.exit(main(args[0] if args else "http://127.0.0.1:8000", "--save" in sys.argv[1:]))
