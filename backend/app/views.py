"""What the web screens see of a run, built from its saved state.

Only output whose task code verified (or that the user typed) is shown, so a
screen can never show an unchecked number (project rule 2). Transactions, even
redacted, never leave the server: the screens get totals, the futures, the cost
of waiting, prices and the reminder plan.
"""

from __future__ import annotations

from typing import Any

SHOWN = ("verified", "entered_by_you", "no_live_prices")


def _output(values: dict, tid: str, task: dict) -> dict:
    return (values.get("outputs") or {}).get(f"{tid}:{task['attempt']}", {})


def _task(tid: str, t: dict) -> dict:
    return {"id": tid, "title": t["title"], "tool": t["tool"], "status": t["status"],
            "attempt": t["attempt"], "error": t.get("error"), "release": t.get("release"),
            "checks": [{"name": e["name"], "passed": e["passed"], "detail": e["detail"]}
                       for e in t.get("evidence", [])]}


def _spending(out: dict) -> dict:
    s = out["summary"]
    return {k: s[k] for k in ("monthly_income", "monthly_spend", "monthly_surplus", "top_categories",
                              "monthly_by_category")} | {
        "subscriptions": [{"merchant": r["merchant"], "monthly": r["amount"]}
                          for r in s["recurring_subscriptions"]]}


def _prices(task: dict, out: dict) -> dict:
    status = task["status"]
    if status == "verified":
        return {"status": status, "query": out["query"], "checked_at": out["checked_at"],
                "target": out["target"], "shown": out["offers"][:out["shown"]],  # shown come first
                "found": len(out["offers"]),
                "left_out": len(out.get("dropped", []))}
    if status == "entered_by_you":
        return {"status": status, "price": out["price"], "reason": out["reason"]}
    return {"status": status, "note": out.get("note"), "reason": out.get("reason")}


def _reminders(gid: str, task: dict, out: dict) -> dict:
    released = task.get("release") == "approved"
    return {"plan": out["plan"], "filename": out["filename"], "release": task.get("release"),
            "file": f"/api/goals/{gid}/files/{out['filename']}" if released else None}


def run_view(goal: dict, values: dict, awaiting: dict | None, busy: bool) -> dict[str, Any]:
    gid = goal["id"]
    tasks = values.get("tasks") or {}
    result: dict[str, Any] = {}
    for tid, t in tasks.items():
        if t["status"] not in SHOWN:
            continue
        out = _output(values, tid, t)
        if t["tool"] == "analyze_spending":
            result["spending"] = _spending(out)
        elif t["tool"] == "compare_futures":
            inp = out["input"]
            result["futures"] = out["futures"] | {"price": inp["price"], "cuts": inp["cuts"],
                                                  "already_saved": inp["already_saved"]}
            result["waiting"] = out.get("waiting")
        elif t["tool"] == "search_prices":
            result["prices"] = _prices(t, out)
        elif t["tool"] == "create_reminders":
            result["reminders"] = _reminders(gid, t, out)
    finished = goal["status"] not in ("running", "awaiting_approval")
    return {
        "id": gid, "goal": goal["text"], "status": goal["status"], "busy": busy,
        "awaiting": awaiting,
        "tasks": [_task(tid, t) for tid, t in tasks.items()],
        "result": result,
        "message": values.get("message") if finished else None,
        "summary": values.get("summary") if finished else None,
    }
