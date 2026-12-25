"""Plan validation (G3, G4). Code, not the LLM, decides whether a plan may run."""

from __future__ import annotations

import json
from decimal import Decimal

from pydantic import ValidationError

from resolute.agent_models import PlannedTask
from resolute.amounts import GoalFacts
from resolute.tools import TOOLS

MIN_TASKS, MAX_TASKS = 2, 7


def _fact(facts: GoalFacts, name: str) -> Decimal | int | None:
    return facts.target if name == "price" else getattr(facts, name)


def _find_cycle(tasks: list[PlannedTask]) -> list[str] | None:
    deps = {t.id: [d for d in t.depends_on] for t in tasks}
    state: dict[str, int] = {}  # 1 visiting, 2 done
    path: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        path.append(node)
        for dep in deps.get(node, []):
            if dep not in deps:
                continue
            if state.get(dep) == 1:
                return path[path.index(dep):] + [dep]
            if state.get(dep) is None and (cycle := visit(dep)):
                return cycle
        path.pop()
        state[node] = 2
        return None

    for node in deps:
        if state.get(node) is None and (cycle := visit(node)):
            return cycle
    return None


def _ancestors(task_id: str, by_id: dict[str, PlannedTask]) -> set[str]:
    seen: set[str] = set()
    stack = list(by_id[task_id].depends_on)
    while stack:
        dep = stack.pop()
        if dep in seen or dep not in by_id:
            continue
        seen.add(dep)
        stack.extend(by_id[dep].depends_on)
    return seen


def _check_args(task: PlannedTask, facts: GoalFacts) -> list[str]:
    spec = TOOLS[task.tool]
    try:
        raw = json.loads(task.args or "{}")
    except json.JSONDecodeError:
        return [f"Task {task.id} has invalid arguments: args must be a JSON object, such as {{}}."]
    if not isinstance(raw, dict):
        return [f"Task {task.id} has invalid arguments: args must be a JSON object, such as {{}}."]
    try:
        args = spec.args_model.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'args'}: {e['msg']}" for e in exc.errors())
        return [f"Task {task.id} has invalid arguments: {problems}."]
    errors = []
    for name, value in args.model_dump(exclude_none=True).items():
        expected = _fact(facts, name)
        if expected is None or Decimal(str(value)) != Decimal(str(expected)):
            errors.append(
                f"Task {task.id} sets {name} to {value}, which is not from your words or the code "
                f"default ({expected}). Leave args as {{}}; code fills them in.")
    return errors


def validate_plan(tasks: list[PlannedTask], facts: GoalFacts, *, has_statement: bool,
                  has_item: bool = False) -> list[str]:
    """Every reason the plan can't run. An empty list means it is valid."""
    errors: list[str] = []
    if not MIN_TASKS <= len(tasks) <= MAX_TASKS:
        errors.append(f"A plan needs 2 to 7 tasks; this one has {len(tasks)}.")
    ids = [t.id for t in tasks]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"Task ids must be unique; {dup} repeats.")
    by_id = {t.id: t for t in tasks}
    for t in tasks:
        for dep in t.depends_on:
            if dep not in by_id:
                errors.append(f"Task {t.id} depends on {dep}, which is not in the plan.")
    cycle = _find_cycle(tasks)
    if cycle:
        errors.append(f"Tasks {' -> '.join(cycle)} form a circular dependency.")

    for t in tasks:
        spec = TOOLS.get(t.tool)
        if spec is None:
            errors.append(f"Task {t.id} uses unknown tool '{t.tool}'. Known tools: {', '.join(TOOLS)}.")
            continue
        errors.extend(_check_args(t, facts))
        if spec.needs_statement and not has_statement:
            errors.append(f"Task {t.id} uses {t.tool}, which needs a bank statement, but none was attached.")
        if t.tool in ("compare_futures", "search_prices") and facts.target is None:
            errors.append(f"Task {t.id} needs the goal's price, but no clear price was found in the goal.")
        if spec.needs_item and not has_item:
            errors.append(f"Task {t.id} uses {t.tool}, which needs the item to buy, but the goal "
                          "names no item.")
        if not cycle and t.id in by_id:
            tools_before = {by_id[a].tool for a in _ancestors(t.id, by_id)}
            for need in spec.needs:
                if need not in tools_before:
                    errors.append(f"Task {t.id} ({t.tool}) must depend on an {need} task.")
    return errors


def topo_order(tasks: list[PlannedTask]) -> list[PlannedTask]:
    """Dependencies first, otherwise in plan order. Call only on a valid plan."""
    done: set[str] = set()
    order: list[PlannedTask] = []
    remaining = list(tasks)
    while remaining:
        ready = next(t for t in remaining if all(d in done for d in t.depends_on))
        order.append(ready)
        done.add(ready.id)
        remaining.remove(ready)
    return order
