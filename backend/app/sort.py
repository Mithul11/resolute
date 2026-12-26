"""Sort each confirmed item: a task, a money goal or just a thought (Prism).

Decisions API (docs read 26 Dec 2026): POST /v2/systemone, model `sarvam-prism`,
one `choice` question per item, options in `criteria`. Each answer has
`probabilities` (one per option, summing to 1), `choice` and `confidence`.

Code picks the option with the highest probability itself, and accepts it only when
that probability is at least the threshold in config (0.80). Below it, the item is
marked `needs_you` and the user chooses. `confidence` is kept for information only.
If Prism fails, every item needs the user: the rest of the app still works.

Context matters: tested live on 26 Dec 2026, "project report" alone scored 0.76;
with its due words and the whole sentence as `state`, 0.97. So the sentence the
user said or typed (numbers removed) is sent as `state` when the app has it.
"""

from __future__ import annotations

from typing import Any

from app.redact import redact_numbers as redact
from app.sarvam import SarvamError

KINDS = {
    "task": "Something the person needs to do",
    "money_goal": "Something the person wants to buy or save money for",
    "thought": "Just a thought or feeling, with nothing to do",
}
STATE = "Things a person said were on their mind."
MAX_ITEMS = 10


def _unsure(item: dict[str, Any]) -> dict[str, Any]:
    return {"id": item["id"], "text": item["text"], "kind": None, "suggested": None,
            "probability": None, "confidence": None, "needs_you": True}


def read_answer(item: dict[str, Any], answer: Any, threshold: float) -> dict[str, Any]:
    probs = answer.get("probabilities") if isinstance(answer, dict) else None
    if not isinstance(probs, dict) or set(probs) != set(KINDS):
        return _unsure(item)
    try:
        values = {k: float(v) for k, v in probs.items()}
    except (TypeError, ValueError):
        return _unsure(item)
    if any(not 0 <= v <= 1 for v in values.values()):
        return _unsure(item)
    best = max(KINDS, key=lambda k: values[k])  # code chooses; ties go to the first kind
    p = values[best]
    confidence = answer.get("confidence")
    sure = p >= threshold
    return {"id": item["id"], "text": item["text"], "kind": best if sure else None, "suggested": best,
            "probability": round(p, 4),
            "confidence": round(float(confidence), 4) if isinstance(confidence, int | float) else None,
            "needs_you": not sure}


def _question(item: dict[str, Any]) -> dict[str, Any]:
    due = item.get("due_words")
    text = f"Item: {redact(item['text'])}" + (f" (due: {redact(due)})" if due else "")
    return {"type": "choice", "criteria": KINDS, "instructions": f"{text}\nWhat kind of item is this?"}


async def sort_items(client: Any, items: list[dict[str, Any]], threshold: float,
                     context: str | None = None) -> tuple[list[dict], str | None]:
    """(sorted items, None) or (items that all need the user, why Prism couldn't help)."""
    questions = {f"q{i}": _question(item) for i, item in enumerate(items)}
    state = f"What the person said: {redact(context)}" if context and context.strip() else STATE
    try:
        body = await client.post("/v2/systemone", {"model": "sarvam-prism", "state": state,
                                                   "questions": questions})
    except SarvamError as exc:
        return [_unsure(i) for i in items], f"Sorting isn't available right now ({exc}). Please choose for each item."
    answers = body.get("answers") if isinstance(body, dict) else None
    answers = answers if isinstance(answers, dict) else {}
    return [read_answer(item, answers.get(f"q{i}"), threshold) for i, item in enumerate(items)], None
