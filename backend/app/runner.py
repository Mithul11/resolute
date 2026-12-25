"""Runs goals through the graph and keeps the goals table in step (G11).

A goal's id is its LangGraph thread id, so a restarted program finds a run by
looking in the goals table, then loads its checkpoint. Runs waiting for the
user (plan approval, a price, releasing a file) ask again; runs that were cut
off continue from their last checkpoint (resume_unfinished).

`answer(request)` gives the user's reply to a pause, or None to leave it waiting:
{"approve": bool} for kind "plan" or "release", {"price": text} for kind "price".
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.db import Store
from app.graph import LLM, State, build_graph, ev
from app.statement import read_statement
from app.tools import Choices
from app.verify import count_data_rows

__all__ = ["MAX_STEPS", "Answer", "Choices", "Runner", "drive_to_end", "resume_unfinished"]

Answer = Callable[[dict], "dict | None"]

MAX_STEPS = 25  # project rule 7
LIMIT_STEP = 1_000_000  # events table step for the runner's own step-limit event


class Runner:
    """One goal. `awaiting` holds the approval request while paused; `result` the final state."""

    def __init__(self, llm: LLM, *, store: Store | None = None,
                 checkpointer: BaseCheckpointSaver | None = None, goal_id: str | None = None,
                 max_steps: int = MAX_STEPS, on_event: Callable[[dict], None] | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, search: Any = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self.store = store or Store.in_memory()
        self.graph = build_graph(llm, self.store, sleep, search=search, now=now).compile(
            checkpointer=checkpointer or InMemorySaver())
        self.goal_id = goal_id
        self.max_steps = max_steps
        self.on_event = on_event
        self.awaiting: dict | None = None
        self.result: dict | None = None

    @property
    def config(self) -> dict:
        return {"configurable": {"thread_id": self.goal_id}}

    async def start(self, goal_text: str, statement: bytes | None, choices: Choices,
                    session_id: str | None = None, *, break_search: bool = False) -> list[dict]:
        state = self.prepare(goal_text, statement, choices, session_id, break_search=break_search)
        return await self._drive(state)

    def prepare(self, goal_text: str, statement: bytes | None, choices: Choices,
                session_id: str | None = None, *, break_search: bool = False) -> State:
        """Read the statement and create the goal; returns the first state. Sets goal_id.

        The web API calls this first, so it can return the goal's id at once and run
        the goal in the background with drive(state)."""
        # Read and redact first, so a bad file fails before anything is saved.
        transactions = read_statement(statement) if statement else []
        rows = count_data_rows(statement) if statement else 0
        self.goal_id = self.store.create_goal(session_id or self.store.create_session(), goal_text)
        state: State = {
            "goal_id": self.goal_id, "goal_text": goal_text, "has_statement": bool(transactions),
            "transactions": [t.model_dump(mode="json") for t in transactions],
            "file_row_count": rows, "choices": choices.model_dump(mode="json"), "tasks": {},
            "outputs": {}, "retry_reasons": {}, "fatal": None, "current": None,
            "break_search": break_search, "asking": None, "price_asks": 0, "releasing": None,
            "release_request": None,
            "status": "running", "message": "", "steps": 0, "events": [],
        }
        return state

    async def drive(self, state: State) -> list[dict]:
        """Run a prepared goal until it pauses or ends."""
        return await self._drive(state)

    async def resume(self, *, approve: bool) -> list[dict]:
        return await self.answer({"approve": approve})

    async def answer(self, value: dict) -> list[dict]:
        """The user's reply to the current pause."""
        self.store.set_goal(self.goal_id, status="running")
        return await self._drive(Command(resume=value))

    async def continue_run(self) -> list[dict]:
        """Carry on from the last checkpoint after the program was stopped."""
        return await self._drive(None)

    async def load(self) -> str:
        """'awaiting', 'unfinished', 'finished' or 'missing' (no checkpoint for this goal)."""
        snapshot = await self.graph.aget_state(self.config)
        if snapshot.interrupts:
            self.awaiting = snapshot.interrupts[0].value
            return "awaiting"
        if snapshot.next:
            return "unfinished"
        if snapshot.values:
            self.result = snapshot.values
            return "finished"
        return "missing"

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
                        for event in update.get("events", []):  # already saved by the node
                            self._emit(events, event)
        except GraphRecursionError:
            message = (f"Stopped: the run reached its {self.max_steps}-step limit before finishing. "
                       "Nothing more will run; verified work is kept.")
            values = (await self.graph.aget_state(self.config)).values
            self.awaiting = None
            self.result = {**values, "status": "step_limit", "message": message}
            self.store.set_goal(self.goal_id, status="step_limit")
            event = ev("run_finished", status="step_limit", message=message)
            self.store.add_events(self.goal_id, LIMIT_STEP, [event])
            self._emit(events, event)
            return events
        snapshot = await self.graph.aget_state(self.config)
        if snapshot.interrupts:
            self.awaiting, self.result = snapshot.interrupts[0].value, None
            self.store.set_goal(self.goal_id, status="awaiting_approval")
        else:
            self.awaiting, self.result = None, snapshot.values
            self.store.set_goal(self.goal_id, status=snapshot.values.get("status", "error"))
        return events


async def drive_to_end(runner: Runner, answer: Answer) -> None:
    """Answer each pause until the run ends, or until `answer` returns None (left waiting)."""
    while runner.awaiting is not None:
        value = answer(runner.awaiting)
        if value is None:
            return
        await runner.answer(value)


async def resume_unfinished(llm: LLM, store: Store, checkpointer: BaseCheckpointSaver, *,
                            answer: Answer, on_event: Callable[[dict], None] | None = None,
                            sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                            search: Any = None) -> list[Runner]:
    """Finish every run the last program left running or waiting for the user."""
    runners = []
    for goal_id in store.unfinished_goals():
        runner = Runner(llm, store=store, checkpointer=checkpointer, goal_id=goal_id,
                        on_event=on_event, sleep=sleep, search=search)
        state = await runner.load()
        if state == "awaiting":
            await drive_to_end(runner, answer)
        elif state == "unfinished":
            await runner.continue_run()
            await drive_to_end(runner, answer)
        elif state == "finished":
            store.set_goal(goal_id, status=runner.result.get("status", "error"))
        else:
            store.set_goal(goal_id, status="error")
            store.add_events(goal_id, LIMIT_STEP, [ev(
                "run_finished", status="error",
                message="This run stopped before anything was saved, so it can't continue. "
                        "Please start the goal again.")])
            continue
        runners.append(runner)
    return runners
