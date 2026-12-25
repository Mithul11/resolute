"""The goal agent: one LangGraph graph with shared typed state (SRS section 7).

intake -> plan -> approve -> execute -> verify -> (execute | recover | finish)

State holds only JSON-ready values, so the checkpointer can be Postgres.
Every node saves its events in the store before returning them, and every
store write is idempotent, so a node that runs again after a crash repeats
nothing. Recovery follows SRS section 8.
"""

from __future__ import annotations

import operator
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from resolute import prompts
from resolute.agent_models import GoalIntake, PlannerReply, SummaryReply
from resolute.amounts import GoalFacts, extract_facts
from resolute.db import Store
from resolute.narrate import fill, format_inr, summary_values, template
from resolute.planning import topo_order, validate_plan
from resolute.sarvam import SarvamError
from resolute.statement import Transaction
from resolute.tools import Choices, FatalToolError, ToolError, TransientToolError, run_check, run_tool

RETRY_DELAYS_S = (2.0, 4.0)  # timeouts, 429, 503: at most 2 retries
MAX_ATTEMPTS = 2  # a failed check is rerun once with the reason


class LLM(Protocol):
    async def chat_json(self, messages: list[dict[str, str]], model: type, *, max_tokens: int) -> Any: ...


class State(TypedDict, total=False):
    goal_id: str
    goal_text: str
    has_statement: bool
    transactions: list[dict]  # already redacted; the raw file is never kept
    file_row_count: int
    choices: dict
    goal: dict
    facts: dict
    tasks: dict[str, dict]  # in run order
    outputs: dict[str, dict]  # "task_id:attempt" -> tool output
    retry_reasons: dict[str, str]  # task_id -> why it is being rerun
    fatal: str | None
    approval: dict
    current: str | None
    status: str
    message: str
    steps: int
    events: Annotated[list[dict], operator.add]


def ev(type_: str, **data: Any) -> dict:
    return {"type": type_, "data": data}


def _next_ready(s: State) -> str | None:
    tasks = s.get("tasks", {})
    for tid, t in tasks.items():
        if t["status"] == "pending" and all(tasks[d]["status"] == "verified" for d in t["depends_on"]):
            return tid
    return None


def _approval(goal: dict, facts: GoalFacts, plan: list[dict], choices: Choices) -> dict:
    def source(name: str) -> str:
        return "default" if name in facts.defaults else "your words"

    cuts = ", ".join(f"{k} {format_inr(v)}" for k, v in choices.cuts.items()) or "none"
    values = [
        {"name": "price", "shown": format_inr(facts.target) if facts.target else "unknown",
         "source": "your words"},
        {"name": "already_saved", "shown": format_inr(facts.already_saved), "source": source("already_saved")},
        {"name": "annual_rate_percent", "shown": f"{facts.annual_rate_percent}%",
         "source": source("annual_rate_percent")},
        {"name": "tenure_months", "shown": f"{facts.tenure_months} months", "source": source("tenure_months")},
        {"name": "cuts", "shown": cuts, "source": "you (command line)"},
        {"name": "unused_subscriptions", "shown": ", ".join(choices.unused) or "none",
         "source": "you (command line)"},
    ]
    return {"goal": goal["title"], "tasks": plan, "values": values}


def _txs(s: State) -> list[Transaction]:
    return [Transaction.model_validate(t) for t in s["transactions"]]


def build_graph(llm: LLM, store: Store,
                sleep: Callable[[float], Awaitable[None]]) -> StateGraph:
    def out(s: State, events: list[dict], **values: Any) -> dict:
        """A node's update. Its events are saved before anyone can show them."""
        store.add_events(s["goal_id"], s["steps"], events)
        return {**values, "steps": s["steps"] + 1, "events": events}

    def end(s: State, status: str, message: str, *events: dict) -> dict:
        return out(s, list(events), status=status, message=message)

    async def intake(s: State) -> dict:
        try:
            goal = await llm.chat_json(prompts.intake_messages(s["goal_text"]), GoalIntake, max_tokens=1500)
        except SarvamError as exc:
            return end(s, "error", f"I couldn't understand the goal: {exc}")
        facts = extract_facts(s["goal_text"], price_text=goal.price_text, saved_text=goal.saved_text)
        store.set_goal(s["goal_id"], structured=goal.model_dump(mode="json"), language=goal.language)
        values: dict[str, Any] = {"goal": goal.model_dump(mode="json"), "facts": facts.model_dump(mode="json")}
        if not s["has_statement"]:
            values.update(status="unsupported", message=prompts.NO_STATEMENT)
        elif goal.goal_type in ("purchase", "saving") and facts.problem:
            values.update(status="needs_input", message=facts.problem)
        else:
            values["status"] = "running"
        return out(s, [ev("goal_understood", title=goal.title, goal_type=goal.goal_type,
                          language=goal.language, defaults=facts.defaults,
                          price=format_inr(facts.target) if facts.target else None)], **values)

    async def plan(s: State) -> dict:
        facts = GoalFacts.model_validate(s["facts"])
        messages = prompts.planner_messages(s["goal"], has_statement=s["has_statement"],
                                            has_price=facts.target is not None)
        errors: list[str] = []
        try:
            for _ in (1, 2):
                reply = await llm.chat_json(messages, PlannerReply, max_tokens=3000)
                if not reply.tasks:
                    return end(s, "unsupported", prompts.UNSUPPORTED)
                errors = validate_plan(reply.tasks, facts, has_statement=s["has_statement"])
                if not errors:
                    break
                messages = [*messages, {"role": "assistant", "content": reply.model_dump_json()},
                            prompts.plan_fix_message(errors)]
        except SarvamError as exc:
            return end(s, "error", f"I couldn't make a plan: {exc}")
        if errors:
            text = "I couldn't make a valid plan, even after one fix. Problems:\n" + \
                   "\n".join(f"- {e}" for e in errors)
            return end(s, "plan_failed", text, ev("plan_rejected", errors=errors))
        ordered = [t.model_dump() for t in topo_order(reply.tasks)]
        tasks = {t["id"]: {**t, "status": "pending", "attempt": 0, "error": None, "failure": None,
                           "evidence": []} for t in ordered}
        approval = _approval(s["goal"], facts, ordered, Choices.model_validate(s["choices"]))
        store.save_tasks(s["goal_id"], ordered)
        store.request_approval(s["goal_id"], "plan", approval)
        return out(s, [ev("plan_ready", tasks=ordered), ev("approval_needed", **approval)],
                   tasks=tasks, approval=approval, status="awaiting_approval")

    def approve(s: State) -> dict:
        decision = interrupt(s["approval"])  # nothing with side effects before this line
        approved = isinstance(decision, dict) and decision.get("approve") is True
        store.decide_approval(s["goal_id"], "plan", "approved" if approved else "rejected")
        if approved:
            return out(s, [], status="running")
        return end(s, "cancelled", prompts.REJECTED)

    async def execute(s: State) -> dict:
        gid, tid = s["goal_id"], _next_ready(s)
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
            inputs = {s["tasks"][d]["tool"]: outputs[f"{d}:{s['tasks'][d]['attempt']}"]
                      for d in task["depends_on"]}
            for retry in range(len(RETRY_DELAYS_S) + 1):
                try:
                    result = run_tool(task["tool"], transactions=_txs(s),
                                      facts=GoalFacts.model_validate(s["facts"]),
                                      choices=Choices.model_validate(s["choices"]), inputs=inputs)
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
                except FatalToolError as exc:  # 401, 402, 403: never retried
                    task.update(status="failed", failure="fatal", error=str(exc))
                    fatal = str(exc)
                    break
                except ToolError as exc:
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

    def verify(s: State) -> dict:
        gid, tid = s["goal_id"], s["current"]
        task = dict(s["tasks"][tid])
        if task["status"] == "failed":  # the tool itself failed; there is nothing to check
            return out(s, [])
        results = run_check(task["tool"], s["outputs"][f"{tid}:{task['attempt']}"],
                            transactions=_txs(s), file_row_count=s["file_row_count"])
        task["evidence"] = [r.model_dump() for r in results]
        store.save_evidence(gid, tid, task["attempt"], task["evidence"])
        failed = [r for r in results if not r.passed]
        if failed:
            task.update(status="failed", failure="check",
                        error="; ".join(f"{r.name}: {r.detail}" for r in failed))
            events = [ev("check_failed", task=tid, attempt=task["attempt"],
                         failed=[r.model_dump() for r in failed])]
        else:
            task["status"] = "verified"
            store.set_task_status(gid, tid, "verified")
            events = [ev("check_passed", task=tid, checks=[r.name for r in results]),
                      ev("task_verified", task=tid)]
        return out(s, events, tasks={**s["tasks"], tid: task})

    def recover(s: State) -> dict:
        """SRS section 8: rerun a failed check once with the reason; otherwise stop the task."""
        gid, tid = s["goal_id"], s["current"]
        tasks = {k: dict(v) for k, v in s["tasks"].items()}
        task = tasks[tid]
        if task["failure"] == "check" and task["attempt"] < MAX_ATTEMPTS:
            task["status"] = "pending"
            store.set_task_status(gid, tid, "pending")
            return out(s, [ev("task_retry", task=tid, next_attempt=task["attempt"] + 1, reason=task["error"]),
                           ev("recovery_chosen", task=tid, choice="rerun once with the reason")],
                       tasks=tasks, retry_reasons={**s.get("retry_reasons", {}), tid: task["error"]})
        store.set_task_status(gid, tid, "failed")
        blocked = {tid}
        for k, t in tasks.items():  # run order, so dependencies come first
            if t["status"] == "pending" and (s.get("fatal") or blocked & set(t["depends_on"])):
                t["status"] = "skipped"
                store.set_task_status(gid, k, "skipped")
                blocked.add(k)
        events = [ev("task_failed", task=tid, error=task["error"])]
        if s.get("fatal"):
            message = f"Stopped the run: {s['fatal']} Retrying can't fix this, so nothing was retried."
            events.append(ev("recovery_chosen", task=tid, choice="stop the run"))
            return out(s, events, tasks=tasks, status="error", message=message)
        events.append(ev("recovery_chosen", task=tid, choice="stop this task and skip what depends on it",
                         skipped=sorted(blocked - {tid})))
        return out(s, events, tasks=tasks)

    async def finish(s: State) -> dict:
        if s["status"] != "running":  # cancelled, unsupported, needs_input, plan_failed, error
            return out(s, [ev("run_finished", status=s["status"], message=s["message"])])
        tasks = s["tasks"]
        if any(t["status"] != "verified" for t in tasks.values()):
            lines = [f"- {t['title']}: {t['status']}" + (f" ({t['error']})" if t["error"] else "")
                     for t in tasks.values()]
            message = "Not every task could be verified, so no result is shown as done.\n" + "\n".join(lines)
            return end(s, "failed", message, ev("run_finished", status="failed", message=message))
        events: list[dict] = []
        message = await _summary(s, events)
        events.append(ev("run_finished", status="done", message=message))
        return out(s, events, status="done", message=message)

    async def _summary(s: State, events: list[dict]) -> str:
        by_tool = {t["tool"]: s["outputs"][f"{tid}:{t['attempt']}"] for tid, t in s["tasks"].items()}
        if "compare_futures" not in by_tool:
            a = by_tool["analyze_spending"]["summary"]
            return (f"Every task was verified. You earn {format_inr(Decimal(a['monthly_income']))} a month, "
                    f"spend {format_inr(Decimal(a['monthly_spend']))} and keep "
                    f"{format_inr(Decimal(a['monthly_surplus']))}.")
        fut = by_tool["compare_futures"]
        values = summary_values(by_tool["analyze_spending"]["summary"], fut["futures"], fut["input"])
        try:
            reply = await llm.chat_json(prompts.summary_messages(values, s["goal"]["language"]),
                                        SummaryReply, max_tokens=2000)
            text, problem = fill(reply.text, values)
        except SarvamError as exc:
            text, problem = None, f"the summary call failed: {exc}"
        if text is None:
            events.append(ev("recovery_chosen", choice="use the fixed template", reason=problem))
            text = template(values)
        return text + "\n\n" + " ".join(fut["futures"]["notes"])

    def route_next(s: State) -> str:
        return "execute" if s["status"] == "running" and _next_ready(s) else "finish"

    g = StateGraph(State)
    for name, fn in [("intake", intake), ("plan", plan), ("approve", approve), ("execute", execute),
                     ("verify", verify), ("recover", recover), ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", lambda s: "plan" if s["status"] == "running" else "finish")
    g.add_conditional_edges("plan", lambda s: "approve" if s["status"] == "awaiting_approval" else "finish")
    g.add_conditional_edges("approve", route_next)
    g.add_edge("execute", "verify")
    g.add_conditional_edges("verify", lambda s: "recover" if s["tasks"][s["current"]]["status"] == "failed"
                            else route_next(s))
    g.add_conditional_edges("recover", route_next)
    g.add_edge("finish", END)
    return g
