"""Getting the summary text, like the planner (G3): the model words it, code checks it.

1. Ask the model. If code rejects the text, send the exact reason back once.
2. If the second text is also rejected, or the call fails, use the fixed template.
Every number in the text is filled in by code either way (narrate.fill).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app import prompts
from app.agent_models import SummaryReply
from app.narrate import TEMPLATE as FIXED_TEMPLATE
from app.narrate import fill, template
from app.sarvam import SarvamError

FIRST, RETRY, TEMPLATE = "first", "retry", "template"


@dataclass
class SummaryResult:
    outcome: str  # first | retry | template
    text: str  # numbers filled in
    raw: str  # the same text with its {placeholders}, for translation
    rejected: list[dict] = field(default_factory=list)  # attempt, the model's text, the reason


async def write_summary(llm: Any, values: dict[str, str], language: str) -> SummaryResult:
    messages = prompts.summary_messages(values, language)
    rejected: list[dict] = []
    for attempt, outcome in ((1, FIRST), (2, RETRY)):
        try:
            reply = await llm.chat_json(messages, SummaryReply, max_tokens=2000)
        except SarvamError as exc:
            rejected.append({"attempt": attempt, "text": None, "reason": f"the summary call failed: {exc}"})
            break
        text, problem = fill(reply.text, values)
        if text is not None:
            return SummaryResult(outcome, text, reply.text, rejected)
        rejected.append({"attempt": attempt, "text": reply.text, "reason": problem})
        messages = [*messages, {"role": "assistant", "content": reply.model_dump_json()},
                    prompts.summary_fix_message(problem)]
    return SummaryResult(TEMPLATE, template(values), FIXED_TEMPLATE, rejected)
