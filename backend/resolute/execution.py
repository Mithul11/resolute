"""Running the plan's tasks (SRS sections 6 and 8): execute, verify, recover, ask the
user for a price when the price search fails, and release a file only after the
user approves it (G7).

Every pause is an `interrupt()` that runs first in its node, so nothing with an
outside effect happens before the answer. Store writes are idempotent.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from langgraph.types import interrupt

from resolute.amounts import GoalFacts, parse_money
from resolute.db import Store
from resolute.narrate import format_inr, waiting_lines
from resolute.reminders import IST, add_months
from resolute.statement import Transaction
from resolute.tools import (
    TOOLS,
    Choices,
    FatalToolError,
    ToolContext,
    ToolError,
    TransientToolError,
    run_check,
    run_tool,
)

RETRY_DELAYS_S = (2.0, 4.0)  # timeouts, 429, 503: at most 2 retries
MAX_ATTEMPTS = 2  # a failed check is rerun once with the reason
MAX_PRICE_ASKS = 2  # an answer code can't read is asked again once
SHOWN_PRICES = 8  # the cheapest verified prices shown in the result
DONE = ("verified", "entered_by_you", "no_live_prices")
ENTERED = "entered by you"
NO_LIVE = "no live prices: you chose to continue without them"


def ev(type_: str, **data: Any) -> dict:
    return {"type": type_, "data": data}


def next_ready(s: dict) -> str | None:
    tasks = s.get("tasks", {})
    for tid, t in tasks.items():
        if t["status"] == "pending" and all(tasks[d]["status"] in DONE for d in t["depends_on"]):
            return tid
    return None


def read_entered_price(text: str) -> Decimal | None:
    """One clear positive amount, not monthly, not a range or income; else None."""
    amounts = parse_money(text, allow_bare=True)
    if len({a.value for a in amounts}) != 1:
        return None
    a = amounts[0]
    if a.monthly or a.in_range or a.income or a.value <= 0:
        return None
    return a.value


def release_request(tid: str, output: dict) -> dict:
    plan = output["plan"]
    first = date.fromisoformat(plan["first"])
    monthly = format_inr(Decimal(plan["monthly"]))
    return {"kind": "release", "task": tid, "filename": output["filename"], "events": plan["months"],
            "first": first.isoformat(), "last": add_months(first, plan["months"] - 1).isoformat(),
            "monthly": monthly, "plan": plan["kind"].replace("_", " "),
            "preview": f"Save {monthly} on the 1st of each month, {plan['months']} reminders",
            "waiting": waiting_lines(output.get("waiting"))}


def task_nodes(llm: Any, store: Store, sleep: Callable[[float], Awaitable[None]], search: Any,
               now: Callable[[], datetime], out: Callable[..., dict]) -> dict[str, Callable]:
    def ctx_for(s: dict, task: dict, outputs: dict) -> ToolContext:
        inputs = {s["tasks"][d]["tool"]: outputs.get(f"{d}:{s['tasks'][d]['attempt']}", {})
                  for d in task["depends_on"]}
        return ToolContext(
            transactions=[Transaction.model_validate(t) for t in s["transactions"]],
            facts=GoalFacts.model_validate(s["facts"]), choices=Choices.model_validate(s["choices"]),
            inputs=inputs, goal=s["goal"], goal_id=s["goal_id"], file_row_count=s["file_row_count"],
            llm=llm, search=search, broken_search=s.get("break_search", False), now=now)

    async def execute(s: dict) -> dict:
        gid, tid = s["goal_id"], next_ready(s)
        task = dict(s["tasks"][tid])
        task["attempt"] += 1
        n, key = task["attempt"], f"{tid}:{task['attempt']}"
        reason = s.get("retry_reasons", {}).get(tid)
        outputs = dict(s.get("outputs", {}))
        events = [ev("task_started", task=tid, tool=task["tool"], attempt=n,
                     **({"reason": reason} if reason else {}))]
        fatal = None
        saved = store.start_attempt(gid, tid, n, reason)  # unique by (task, number)
        store.set_task_status(gid, tid, "running")
        if saved is not None:  # this attempt already ran before a restart: reuse it
            outputs[key] = saved
            task.update(status="running", error=None, failure=None)
        else:
            ctx = ctx_for(s, task, outputs)
            for retry in range(len(RETRY_DELAYS_S) + 1):
                try:
                    result = run_tool(task["tool"], ctx)
                    if inspect.isawaitable(result):
                        result = await result
                except TransientToolError as exc:
                    if retry == len(RETRY_DELAYS_S):
                        task.update(status="failed", failure="tool",
                                    error=f"{exc} Still failing after {retry} retries.")
                        break
                    wait = RETRY_DELAYS_S[retry]
                    events.append(ev("task_retry", task=tid, attempt=n, retry=retry + 1,
                                     wait_seconds=wait, reason=str(exc)))
                    await sleep(wait)
                    continue
                except FatalToolError as exc:  # Sarvam 401, 402, 403: never retried
                    task.update(status="failed", failure="fatal", error=str(exc))
                    fatal = str(exc)
                    break
                except ToolError as exc:  # retrying can't help, so it is not retried
                    task.update(status="failed", failure="tool", error=str(exc))
                    break
                outputs[key] = result
                task.update(status="running", error=None, failure=None)
                break
            if task["status"] == "failed":
                store.finish_attempt(gid, tid, n, status="failed", error=task["error"])
            else:
                store.finish_attempt(gid, tid, n, status="ran", output=outputs[key])
        return out(s, events, tasks={**s["tasks"], tid: task}, outputs=outputs, current=tid,
                   fatal=fatal)

    def verify(s: dict) -> dict:
        gid, tid = s["goal_id"], s["current"]
        task = dict(s["tasks"][tid])
        if task["status"] == "failed":  # the tool itself failed; there is nothing to check
            return out(s, [])
        output = s["outputs"][f"{tid}:{task['attempt']}"]
        results = run_check(task["tool"], output, ctx_for(s, task, s["outputs"]))
        task["evidence"] = [r.model_dump() for r in results]
        store.save_evidence(gid, tid, task["attempt"], task["evidence"])
        failed = [r for r in results if not r.passed]
        if failed:
            task.update(status="failed", failure="check",
                        error="; ".join(f"{r.name}: {r.detail}" for r in failed))
            return out(s, [ev("check_failed", task=tid, attempt=task["attempt"],
                              failed=[r.model_dump() for r in failed])], tasks={**s["tasks"], tid: task})
        task["status"] = "verified"
        store.set_task_status(gid, tid, "verified")
        events = [ev("check_passed", task=tid, checks=[r.name for r in results]), ev("task_verified", task=tid)]
        if task["tool"] == "search_prices":
            events.insert(0, ev("prices_found", task=tid, query=output["query"],
                                kept=len(output["offers"]), left_out=len(output["dropped"])))
        values: dict[str, Any] = {"tasks": {**s["tasks"], tid: task}}
        if TOOLS[task["tool"]].release:  # G7: ask before the file is released
            request = release_request(tid, output)
            store.request_approval(gid, f"release:{tid}", request)
            events.append(ev("approval_needed", **request))
            values.update(releasing=tid, release_request=request)
        return out(s, events, **values)

    def release(s: dict) -> dict:
        decision = interrupt(s["release_request"])  # nothing with side effects before this line
        gid, tid = s["goal_id"], s["releasing"]
        task = dict(s["tasks"][tid])
        output = s["outputs"][f"{tid}:{task['attempt']}"]
        approved = isinstance(decision, dict) and decision.get("approve") is True
        store.decide_approval(gid, f"release:{tid}", "approved" if approved else "rejected")
        task["release"] = "approved" if approved else "rejected"
        if approved:
            store.save_artifact(gid, tid, output["filename"], output["mime"], output["ics"].encode("utf-8"))
            event = ev("artifact_released", task=tid, filename=output["filename"])
        else:
            event = ev("release_rejected", task=tid, filename=output["filename"],
                       message="You said no, so the file was not released.")
        return out(s, [event], tasks={**s["tasks"], tid: task}, releasing=None, release_request=None)

    def recover(s: dict) -> dict:
        """SRS section 8: rerun a failed check once; ask for a price; else stop the task."""
        gid, tid = s["goal_id"], s["current"]
        tasks = {k: dict(v) for k, v in s["tasks"].items()}
        task = tasks[tid]
        if task["failure"] == "check" and task["attempt"] < MAX_ATTEMPTS:
            task["status"] = "pending"
            store.set_task_status(gid, tid, "pending")
            return out(s, [ev("task_retry", task=tid, next_attempt=task["attempt"] + 1, reason=task["error"]),
                           ev("recovery_chosen", task=tid, choice="rerun once with the reason")],
                       tasks=tasks, retry_reasons={**s.get("retry_reasons", {}), tid: task["error"]})
        events = [ev("task_failed", task=tid, error=task["error"])]
        if TOOLS[task["tool"]].ask_price_on_failure and not s.get("fatal"):
            task["status"] = "waiting_for_you"
            store.set_task_status(gid, tid, "waiting_for_you")
            events.append(ev("recovery_chosen", task=tid, choice="ask you for a price",
                             reason=task["error"]))
            return out(s, events, tasks=tasks, asking=tid, price_asks=0)
        store.set_task_status(gid, tid, "failed")
        blocked = {tid}
        for k, t in tasks.items():  # run order, so dependencies come first
            if t["status"] == "pending" and (s.get("fatal") or blocked & set(t["depends_on"])):
                t["status"] = "skipped"
                store.set_task_status(gid, k, "skipped")
                blocked.add(k)
        if s.get("fatal"):
            message = f"Stopped the run: {s['fatal']} Retrying can't fix this, so nothing was retried."
            events.append(ev("recovery_chosen", task=tid, choice="stop the run"))
            return out(s, events, tasks=tasks, status="error", message=message)
        events.append(ev("recovery_chosen", task=tid, choice="stop this task and skip what depends on it",
                         skipped=sorted(blocked - {tid})))
        return out(s, events, tasks=tasks)

    def ask_user(s: dict) -> dict:
        """SRS section 8 (A5): the search failed, so ask the user to type a price."""
        tid = s["asking"]
        task = dict(s["tasks"][tid])
        answer = interrupt({  # nothing with side effects before this line
            "kind": "price", "task": tid, "item": s["goal"].get("item"), "reason": task["error"],
            "again": s.get("price_asks", 0) > 0,
            "question": "The live price search failed. Type a price you found, or press Enter "
                        "to continue without live prices."})
        text = str(answer.get("price") or "").strip() if isinstance(answer, dict) else ""
        value = read_entered_price(text) if text else None
        asks = s.get("price_asks", 0) + 1
        if text and value is None and asks < MAX_PRICE_ASKS:
            return out(s, [ev("price_unclear", task=tid, message="I couldn't read one price there. "
                              "Please type one amount, such as 54,990.")], price_asks=asks)
        base = {"reason": task["error"], "checked_at": now().isoformat()}
        if value is not None:
            status = "entered_by_you"
            output = {**base, "mode": status, "label": ENTERED, "price": str(value)}
            event = ev("price_entered", task=tid, price=format_inr(value), label=ENTERED)
        else:
            status = "no_live_prices"
            note = "your answer had no clear price" if text else "you pressed Enter"
            output = {**base, "mode": status, "label": NO_LIVE, "note": note}
            event = ev("continued_without_prices", task=tid, label=NO_LIVE, note=note)
        task["status"] = status
        store.set_task_status(s["goal_id"], tid, status)
        outputs = {**s["outputs"], f"{tid}:{task['attempt']}": output}
        return out(s, [event], tasks={**s["tasks"], tid: task}, outputs=outputs, asking=None)

    return {"execute": execute, "verify": verify, "release": release, "recover": recover,
            "ask_user": ask_user}


def when_checked(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


ARTICLE = "price listed in an article, confirm with the shop"


def price_lines(output: dict) -> list[str]:
    """Shown prices, each saying where it came from. Article prices are never called live."""
    shown = output["offers"][:output.get("shown", SHOWN_PRICES)]
    articles = sum(o["source"] == "article" for o in shown)
    head = (f"Prices found by search ({when_checked(output['checked_at'])}; "
            f"search: \"{output['query']}\")")
    if articles == len(shown):
        head += ". All come from articles, not shop pages: confirm each price with the shop:"
    else:
        head += f". {len(shown) - articles} from shop pages, {articles} from articles:"
    lines = [head]
    for o in shown:
        where = (f"{ARTICLE}" + (f", page dated {o['page_date']}" if o.get("page_date") else ", page has no date")
                 if o["source"] == "article" else f"shop page, checked {when_checked(o['checked_at'])}")
        lines.append(f"- {o['name']}: {format_inr(Decimal(o['price']))} ({o['budget']}), {where}. "
                     f"{o['shop']} {o['url']}")
    if len(output["offers"]) > len(shown):
        lines.append(f"  ...and {len(output['offers']) - len(shown)} more verified prices not shown.")
    return lines


def results_text(s: dict) -> str:
    """Code-written lines for prices and reminders. No LLM writes these."""
    lines: list[str] = []
    if s.get("break_search"):
        lines.append("TEST: price search broken on purpose.")
    for tid, t in s["tasks"].items():
        output = s["outputs"].get(f"{tid}:{t['attempt']}", {})
        if t["tool"] == "search_prices" and t["status"] == "verified":
            lines += price_lines(output)
        elif t["tool"] == "search_prices" and t["status"] == "entered_by_you":
            lines.append(f"Price {ENTERED}: {format_inr(Decimal(output['price']))}. "
                         f"No live prices, because {output['reason']}")
        elif t["tool"] == "search_prices" and t["status"] == "no_live_prices":
            lines.append(f"Prices: {NO_LIVE} ({output['note']}). The search failed: {output['reason']}")
        elif t["tool"] == "create_reminders" and t["status"] == "verified":
            if t.get("release") == "approved":
                req = release_request(tid, output)
                lines.append(f"Saving reminders: {req['filename']}, {req['events']} monthly reminders of "
                             f"{req['monthly']} from {req['first']} to {req['last']} (released after "
                             "your approval).")
            else:
                lines.append("Saving reminders: not released, because you said no.")
    return "\n".join(lines)
