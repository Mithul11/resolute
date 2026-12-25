"""The goal agent: one LangGraph graph with shared typed state (SRS section 7).

intake -> plan -> approve -> execute -> verify -> (execute | recover | finish)

State holds only JSON-ready values, so step 4 can swap the in-memory
checkpointer for Postgres. Nodes add events to state instead of printing.
"""

from __future__ import annotations

import operator
from decimal import Decimal
from typing import Annotated, Any, Callable, Protocol, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from resolute import prompts
from resolute.agent_models import GoalIntake, PlannerReply, SummaryReply
from resolute.amounts import GoalFacts, extract_facts
from resolute.narrate import fill, format_inr, summary_values, template
from resolute.planning import topo_order, validate_plan
from resolute.sarvam import SarvamError
from resolute.statement import Transaction, read_statement
from resolute.tools import Choices, ToolError, run_check, run_tool
from resolute.verify import count_data_rows

__all__ = ["Choices", "Runner", "build_graph"]

MAX_STEPS = 25  # CLAUDE.md rule 7


class LLM(Protocol):
    async def chat_json(self, messages: list[dict[str, str]], model: type, *, max_tokens: int) -> Any: ...


class State(TypedDict, total=False):
    goal_text: str
    has_statement: bool
    transactions: list[dict]  # already redacted
    file_row_count: int
    choices: dict
    goal: dict
    facts: dict
    tasks: dict[str, dict]  # in run order
    outputs: dict[str, dict]  # "task_id:attempt" -> tool output
    approval: dict
    current: str | None
    status: str
    message: str
    steps: int
    events: Annotated[list[dict], operator.add]


def ev(type_: str, **data: Any) -> dict:
    return {"type": type_, "data": data}


def _end(s: State, status: str, message: str, *events: dict) -> dict:
    return {"status": status, "message": message, "steps": s["steps"] + 1, "events": list(events)}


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


def build_graph(llm: LLM) -> StateGraph:
    async def intake(s: State) -> dict:
        try:
            goal = await llm.chat_json(prompts.intake_messages(s["goal_text"]), GoalIntake, max_tokens=1500)
        except SarvamError as exc:
            return _end(s, "error", f"I couldn't understand the goal: {exc}")
        facts = extract_facts(s["goal_text"], price_text=goal.price_text, saved_text=goal.saved_text)
        out = {"goal": goal.model_dump(mode="json"), "facts": facts.model_dump(mode="json"),
               "steps": s["steps"] + 1,
               "events": [ev("goal_understood", title=goal.title, goal_type=goal.goal_type,
                             language=goal.language, price=format_inr(facts.target) if facts.target else None,
                             defaults=facts.defaults)]}
        if not s["has_statement"]:
            out.update(status="unsupported", message=prompts.NO_STATEMENT)
        elif goal.goal_type in ("purchase", "saving") and facts.problem:
            out.update(status="needs_input", message=facts.problem)
        else:
            out["status"] = "running"
        return out

    async def plan(s: State) -> dict:
        facts = GoalFacts.model_validate(s["facts"])
        messages = prompts.planner_messages(s["goal"], has_statement=s["has_statement"],
                                            has_price=facts.target is not None)
        errors: list[str] = []
        try:
            for attempt in (1, 2):
                reply = await llm.chat_json(messages, PlannerReply, max_tokens=3000)
                if not reply.tasks:
                    return _end(s, "unsupported", prompts.UNSUPPORTED)
                errors = validate_plan(reply.tasks, facts, has_statement=s["has_statement"])
                if not errors:
                    break
                messages = [*messages, {"role": "assistant", "content": reply.model_dump_json()},
                            prompts.plan_fix_message(errors)]
        except SarvamError as exc:
            return _end(s, "error", f"I couldn't make a plan: {exc}")
        if errors:
            text = "I couldn't make a valid plan, even after one fix. Problems:\n" + \
                   "\n".join(f"- {e}" for e in errors)
            return _end(s, "plan_failed", text, ev("plan_rejected", errors=errors))
        ordered = [t.model_dump() for t in topo_order(reply.tasks)]
        tasks = {t["id"]: {**t, "status": "pending", "attempt": 0, "error": None, "evidence": []}
                 for t in ordered}
        approval = _approval(s["goal"], facts, ordered, Choices.model_validate(s["choices"]))
        return {"tasks": tasks, "approval": approval, "status": "awaiting_approval",
                "steps": s["steps"] + 1,
                "events": [ev("plan_ready", tasks=ordered), ev("approval_needed", **approval)]}

    def approve(s: State) -> dict:
        decision = interrupt(s["approval"])  # nothing with side effects before this line
        if isinstance(decision, dict) and decision.get("approve") is True:
            return {"status": "running", "steps": s["steps"] + 1}
        return _end(s, "cancelled", prompts.REJECTED)

    def execute(s: State) -> dict:
        tid = _next_ready(s)
        task = dict(s["tasks"][tid])
        task["attempt"] += 1
        key = f"{tid}:{task['attempt']}"
        outputs = dict(s.get("outputs", {}))
        events = [ev("task_started", task=tid, tool=task["tool"], attempt=task["attempt"])]
        if key not in outputs:  # an attempt never runs twice
            inputs = {s["tasks"][d]["tool"]: outputs[f"{d}:{s['tasks'][d]['attempt']}"]
                      for d in task["depends_on"]}
            try:
                outputs[key] = run_tool(
                    task["tool"],
                    transactions=[Transaction.model_validate(t) for t in s["transactions"]],
                    facts=GoalFacts.model_validate(s["facts"]),
                    choices=Choices.model_validate(s["choices"]), inputs=inputs)
                task["status"] = "running"
            except ToolError as exc:
                task.update(status="failed", error=str(exc))
        return {"tasks": {**s["tasks"], tid: task}, "outputs": outputs, "current": tid,
                "steps": s["steps"] + 1, "events": events}

    def verify(s: State) -> dict:
        tid = s["current"]
        task = dict(s["tasks"][tid])
        if task["status"] == "failed":  # the tool itself failed; there is nothing to check
            return {"steps": s["steps"] + 1}
        output = s["outputs"][f"{tid}:{task['attempt']}"]
        results = run_check(task["tool"], output,
                            transactions=[Transaction.model_validate(t) for t in s["transactions"]],
                            file_row_count=s["file_row_count"])
        task["evidence"] = [r.model_dump() for r in results]
        failed = [r for r in results if not r.passed]
        if failed:
            task.update(status="failed", error="; ".join(f"{r.name}: {r.detail}" for r in failed))
            events = [ev("check_failed", task=tid, failed=[r.model_dump() for r in failed])]
        else:
            task["status"] = "verified"
            events = [ev("check_passed", task=tid, checks=[r.name for r in results]),
                      ev("task_verified", task=tid)]
        return {"tasks": {**s["tasks"], tid: task}, "steps": s["steps"] + 1, "events": events}

    def recover(s: State) -> dict:
        """Step 3: stop the failed task and skip what depends on it. Retries come in step 4."""
        tid = s["current"]
        tasks = {k: dict(v) for k, v in s["tasks"].items()}
        blocked = {tid}
        for k, t in tasks.items():  # run order, so dependencies come first
            if t["status"] == "pending" and blocked & set(t["depends_on"]):
                t["status"] = "skipped"
                blocked.add(k)
        return {"tasks": tasks, "steps": s["steps"] + 1, "events": [
            ev("task_failed", task=tid, error=tasks[tid]["error"]),
            ev("recovery_chosen", task=tid, choice="stop this task and skip what depends on it",
               skipped=sorted(blocked - {tid}))]}

    async def finish(s: State) -> dict:
        if s["status"] != "running":  # cancelled, unsupported, needs_input, plan_failed, error
            return {"steps": s["steps"] + 1,
                    "events": [ev("run_finished", status=s["status"], message=s["message"])]}
        tasks = s["tasks"]
        if any(t["status"] != "verified" for t in tasks.values()):
            lines = [f"- {t['title']}: {t['status']}" + (f" ({t['error']})" if t["error"] else "")
                     for t in tasks.values()]
            message = "Not every task could be verified, so no result is shown as done.\n" + "\n".join(lines)
            return _end(s, "failed", message, ev("run_finished", status="failed", message=message))
        events: list[dict] = []
        message = await _summary(s, events)
        events.append(ev("run_finished", status="done", message=message))
        return {"status": "done", "message": message, "steps": s["steps"] + 1, "events": events}

    async def _summary(s: State, events: list[dict]) -> str:
        by_tool = {t["tool"]: s["outputs"][f"{tid}:{t['attempt']}"] for tid, t in s["tasks"].items()}
        if "compare_futures" not in by_tool:
            a = by_tool["analyze_spending"]["summary"]
            return (f"Every task was verified. You earn {format_inr(Decimal(a['monthly_income']))} a month, "
                    f"spend {format_inr(Decimal(a['monthly_spend']))} and keep {format_inr(Decimal(a['monthly_surplus']))}.")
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


class Runner:
    """Runs one goal. `awaiting` holds the approval request while paused; `result` the final state."""

    def __init__(self, llm: LLM, *, max_steps: int = MAX_STEPS,
                 on_event: Callable[[dict], None] | None = None) -> None:
        self.graph = build_graph(llm).compile(checkpointer=InMemorySaver())
        self.config = {"configurable": {"thread_id": str(uuid4())}}
        self.max_steps = max_steps
        self.on_event = on_event
        self.awaiting: dict | None = None
        self.result: dict | None = None

    async def start(self, goal_text: str, statement: bytes | None, choices: Choices) -> list[dict]:
        transactions = read_statement(statement) if statement else []
        state: State = {
            "goal_text": goal_text, "has_statement": bool(transactions),
            "transactions": [t.model_dump(mode="json") for t in transactions],
            "file_row_count": count_data_rows(statement) if statement else 0,
            "choices": choices.model_dump(mode="json"), "tasks": {}, "outputs": {},
            "current": None, "status": "running", "message": "", "steps": 0, "events": [],
        }
        return await self._drive(state)

    async def resume(self, *, approve: bool) -> list[dict]:
        return await self._drive(Command(resume={"approve": approve}))

    def _emit(self, events: list[dict], event: dict) -> None:
        events.append(event)
        if self.on_event:
            self.on_event(event)

    async def _drive(self, graph_input: Any) -> list[dict]:
        before = (await self.graph.aget_state(self.config)).values or {}
        budget = self.max_steps - before.get("steps", 0)
        config = {**self.config, "recursion_limit": max(budget, 1)}
        events: list[dict] = []
        try:
            async for chunk in self.graph.astream(graph_input, config, stream_mode="updates"):
                for node, update in chunk.items():
                    if not node.startswith("__") and update:
                        for event in update.get("events", []):
                            self._emit(events, event)
        except GraphRecursionError:
            message = (f"Stopped: the run reached its {self.max_steps}-step limit before finishing. "
                       "Nothing more will run; verified work is kept.")
            values = (await self.graph.aget_state(self.config)).values
            self.awaiting = None
            self.result = {**values, "status": "step_limit", "message": message}
            self._emit(events, ev("run_finished", status="step_limit", message=message))
            return events
        snapshot = await self.graph.aget_state(self.config)
        if snapshot.interrupts:
            self.awaiting, self.result = snapshot.interrupts[0].value, None
        else:
            self.awaiting, self.result = None, snapshot.values
        return events
