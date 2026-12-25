"""Getting a plan (G3, G4): the model proposes, code validates, code falls back.

1. Ask the model. If code rejects the plan, send the exact reasons back once.
   For a purchase or saving goal our tools fit, an empty plan is rejected too.
2. If the second plan is also rejected, use a fixed safe plan built by code from
   what the goal and the inputs allow. It is still shown for approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from resolute import prompts
from resolute.agent_models import PlannedTask, PlannerReply
from resolute.amounts import GoalFacts
from resolute.planning import validate_plan

FIRST, RETRY, FIXED, UNSUPPORTED, FAILED = "first", "retry", "fixed", "unsupported", "failed"
BUYING = ("purchase", "saving")


@dataclass
class PlanResult:
    outcome: str  # first | retry | fixed | unsupported | failed
    tasks: list[PlannedTask] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)  # each rejected plan and its reasons


def _task(tid: str, tool: str, title: str, deps: list[str], done: str) -> PlannedTask:
    return PlannedTask(id=tid, title=title, tool=tool, args="{}", depends_on=deps, done_when=done)


def fixed_plan(facts: GoalFacts, *, has_statement: bool, has_item: bool) -> list[PlannedTask]:
    """The safe plan: every tool the inputs allow, in a valid order."""
    tasks: list[PlannedTask] = []
    if has_statement:
        tasks.append(_task("t1", "analyze_spending", "Read your statement: income, spending and surplus",
                           [], "the spending check passes"))
        if facts.target is not None:
            tasks.append(_task("t2", "compare_futures", "Compare three ways to pay for the goal",
                               ["t1"], "the futures check passes"))
    if has_item and facts.target is not None:
        tasks.append(_task("t3", "search_prices", "Search current prices within your budget",
                           [], "the price check passes"))
    if any(t.tool == "compare_futures" for t in tasks):
        tasks.append(_task("t4", "create_reminders", "Make a calendar file of monthly saving reminders",
                           ["t2"], "the reminder check passes and you approve the file"))
    return tasks


async def propose_plan(llm: Any, goal: dict, facts: GoalFacts, *, has_statement: bool) -> PlanResult:
    has_item = bool(goal.get("item"))
    messages = prompts.planner_messages(goal, has_statement=has_statement, has_price=facts.target is not None)
    rejected: list[dict] = []
    fixed = fixed_plan(facts, has_statement=has_statement, has_item=has_item)
    fixed_ok = not validate_plan(fixed, facts, has_statement=has_statement, has_item=has_item)
    for outcome in (FIRST, RETRY):
        reply = await llm.chat_json(messages, PlannerReply, max_tokens=3000)
        if not reply.tasks:
            # A purchase or saving goal that our tools fit is never "unsupported": say so and retry.
            if goal.get("goal_type") not in BUYING or not fixed_ok:
                return PlanResult(UNSUPPORTED, rejected=rejected)
            errors = ["The plan has no tasks, but this goal can use these tools: "
                      + ", ".join(t.tool for t in fixed) + "."]
        else:
            errors = validate_plan(reply.tasks, facts, has_statement=has_statement, has_item=has_item)
        if not errors:
            return PlanResult(outcome, reply.tasks, rejected)
        rejected.append({"tasks": [t.model_dump() for t in reply.tasks], "errors": errors,
                         "cannot_do": reply.cannot_do})
        messages = [*messages, {"role": "assistant", "content": reply.model_dump_json()},
                    prompts.plan_fix_message(errors)]
    if not fixed_ok:
        return PlanResult(FAILED, rejected=rejected)  # too little to plan, e.g. one usable tool
    return PlanResult(FIXED, fixed, rejected)
