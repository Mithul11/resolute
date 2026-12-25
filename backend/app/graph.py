"""The goal agent: one LangGraph graph with shared typed state (SRS section 7).

intake -> plan -> approve -> execute -> verify -> (execute | release | recover | finish)
recover -> (execute | ask_user | finish); the task nodes live in execution.py.

State holds only JSON-ready values, so the checkpointer can be Postgres.
Every node saves its events in the store before returning them, and every
store write is idempotent, so a node that runs again after a crash repeats
nothing. Recovery follows SRS section 8.
"""

from __future__ import annotations

import operator
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import prompts
from app.agent_models import GoalIntake
from app.amounts import GoalFacts, extract_facts
from app.db import Store
from app.execution import DONE, ev, next_ready, results_text, task_nodes
from app.localize import FIXED_SENTENCES, fixed_summary, machine_translated, normalise
from app.narrate import format_inr, summary_values
from app.planner import FAILED, FIXED, UNSUPPORTED, propose_plan
from app.summary import TEMPLATE as SUMMARY_TEMPLATE
from app.summary import write_summary
from app.mayura import translate_summary
from app.planning import topo_order
from app.sarvam import SarvamError
from app.search import build_query
from app.tools import Choices

__all__ = ["LLM", "State", "build_graph", "ev"]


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
    break_search: bool  # "Break a tool": the search goes to an unreachable address
    asking: str | None  # task waiting for the user to type a price
    price_asks: int
    releasing: str | None  # task whose file waits for the user's approval (G7)
    release_request: dict | None
    approval: dict
    current: str | None
    status: str
    message: str
    summary: dict | None  # the futures summary alone: text and language, for Bulbul
    steps: int
    events: Annotated[list[dict], operator.add]


def _approval(goal: dict, facts: GoalFacts, plan: list[dict], choices: Choices, *,
              break_search: bool) -> dict:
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
    if any(t["tool"] == "search_prices" for t in plan):  # built from the item and price only
        values.append({"name": "search_query", "shown": build_query(goal["item"], facts.target),
                       "source": "built by code from the item and your price"})
        if break_search:
            values.append({"name": "test_mode", "shown": "price search broken on purpose",
                           "source": "you (--break-search)"})
    return {"kind": "plan", "goal": goal["title"], "tasks": plan, "values": values}


def build_graph(llm: LLM, store: Store, sleep: Callable[[float], Awaitable[None]], *,
                search: Any = None, now: Callable[[], datetime] | None = None) -> StateGraph:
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
        try:
            result = await propose_plan(llm, s["goal"], facts, has_statement=s["has_statement"])
        except SarvamError as exc:
            return end(s, "error", f"I couldn't make a plan: {exc}")
        events = [ev("plan_rejected", attempt=n, errors=r["errors"]) for n, r in enumerate(result.rejected, 1)]
        if result.outcome == UNSUPPORTED:
            return end(s, "unsupported", prompts.UNSUPPORTED, *events)
        if result.outcome == FAILED:
            text = "I couldn't make a valid plan, even after one fix. Problems:\n" + \
                   "\n".join(f"- {e}" for e in result.rejected[-1]["errors"])
            return end(s, "plan_failed", text, *events)
        if result.outcome == FIXED:
            events.append(ev("recovery_chosen", choice="use the fixed plan built by code",
                             reason="the model's plan was rejected twice"))
        ordered = [t.model_dump() for t in topo_order(result.tasks)]
        tasks = {t["id"]: {**t, "status": "pending", "attempt": 0, "error": None, "failure": None,
                           "evidence": []} for t in ordered}
        approval = _approval(s["goal"], facts, ordered, Choices.model_validate(s["choices"]),
                             break_search=s.get("break_search", False))
        approval["made_by"] = ("code: a fixed safe plan, because the model's plan was rejected twice"
                               if result.outcome == FIXED else "the model, checked by code")
        store.save_tasks(s["goal_id"], ordered)
        store.request_approval(s["goal_id"], "plan", approval)
        return out(s, [*events, ev("plan_ready", tasks=ordered), ev("approval_needed", **approval)],
                   tasks=tasks, approval=approval, status="awaiting_approval")

    def approve(s: State) -> dict:
        decision = interrupt(s["approval"])  # nothing with side effects before this line
        approved = isinstance(decision, dict) and decision.get("approve") is True
        store.decide_approval(s["goal_id"], "plan", "approved" if approved else "rejected")
        if approved:
            return out(s, [], status="running")
        return end(s, "cancelled", prompts.REJECTED)

    async def finish(s: State) -> dict:
        if s["status"] != "running":  # cancelled, unsupported, needs_input, plan_failed, error
            return out(s, [ev("run_finished", status=s["status"], message=s["message"])])
        tasks = s["tasks"]
        if any(t["status"] not in DONE for t in tasks.values()):
            lines = [f"- {t['title']}: {t['status']}" + (f" ({t['error']})" if t["error"] else "")
                     for t in tasks.values()]
            message = "Not every task could be verified, so no result is shown as done.\n" + "\n".join(lines)
            if s.get("break_search"):
                message = "TEST: price search broken on purpose.\n" + message
            return end(s, "failed", message, ev("run_finished", status="failed", message=message))
        events: list[dict] = []
        summary: dict = {}  # the futures summary once written: text, language, ...
        message = await _summary(s, events, summary)
        extra = results_text(s)
        message = f"{message}\n\n{extra}" if extra else message
        events.append(ev("run_finished", status="done", message=message))
        return out(s, events, status="done", message=message,
                   summary=summary or None)

    async def _summary(s: State, events: list[dict], summary: dict) -> str:
        by_tool = {t["tool"]: s["outputs"][f"{tid}:{t['attempt']}"] for tid, t in s["tasks"].items()}
        if "analyze_spending" not in by_tool:
            return "Every task was done."
        if "compare_futures" not in by_tool:
            a = by_tool["analyze_spending"]["summary"]
            return (f"Every task was verified. You earn {format_inr(Decimal(a['monthly_income']))} a month, "
                    f"spend {format_inr(Decimal(a['monthly_spend']))} and keep "
                    f"{format_inr(Decimal(a['monthly_surplus']))}.")
        fut = by_tool["compare_futures"]
        analysis = by_tool["analyze_spending"]["summary"]
        wanted = normalise(s["goal"].get("language"))
        if wanted in FIXED_SENTENCES:  # approved fixed sentences: no model, no Mayura
            text = fixed_summary(wanted, analysis, fut["futures"], fut["input"])
            events.append(ev("summary_written", language=wanted, how="fixed sentences"))
            summary.update(text=text, language=wanted)
            return text + "\n\n" + " ".join(fut["futures"]["notes"])
        values = summary_values(analysis, fut["futures"], fut["input"])
        result = await write_summary(llm, values, "en-IN")  # Mayura translates it after
        events.extend(ev("summary_rejected", **r) for r in result.rejected)  # text holds no numbers
        if result.outcome == SUMMARY_TEMPLATE:
            events.append(ev("recovery_chosen", choice="use the fixed template",
                             reason=result.rejected[-1]["reason"]))
        text = result.text
        summary.update(text=text, language="en-IN")
        if wanted != "en-IN":
            translated, problem = await translate_summary(llm, result.raw, values, wanted)
            if translated is None:
                events.append(ev("recovery_chosen", choice="show the English summary", reason=problem))
            else:
                events.append(ev("summary_translated", language=wanted, how="machine translated"))
                summary.update(text=translated, language=wanted, machine_translated=True, english=text)
                text = machine_translated(translated, text)
        return text + "\n\n" + " ".join(fut["futures"]["notes"])

    def route_next(s: State) -> str:
        return "execute" if s["status"] == "running" and next_ready(s) else "finish"

    def after_verify(s: State) -> str:
        if s["tasks"][s["current"]]["status"] == "failed":
            return "recover"
        return "release" if s.get("releasing") else route_next(s)

    nodes = task_nodes(llm, store, sleep, search, now or (lambda: datetime.now(UTC)), out)
    g = StateGraph(State)
    for name, fn in [("intake", intake), ("plan", plan), ("approve", approve), *nodes.items(),
                     ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", lambda s: "plan" if s["status"] == "running" else "finish")
    g.add_conditional_edges("plan", lambda s: "approve" if s["status"] == "awaiting_approval" else "finish")
    g.add_conditional_edges("approve", route_next)
    g.add_edge("execute", "verify")
    g.add_conditional_edges("verify", after_verify)
    g.add_conditional_edges("release", route_next)
    g.add_conditional_edges("recover", lambda s: "ask_user" if s.get("asking") else route_next(s))
    g.add_conditional_edges("ask_user", lambda s: "ask_user" if s.get("asking") else route_next(s))
    g.add_edge("finish", END)
    return g
