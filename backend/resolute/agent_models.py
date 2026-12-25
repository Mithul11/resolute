"""What the LLM may return. Pydantic checks content as well as shape: Sarvam 105B
has returned "..." placeholders that pass a strict schema (see CLAUDE.md)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

LANGUAGE = re.compile(r"^[a-z]{2}-IN$")


def _real_text(value: str) -> str:
    text = value.strip()
    if not text or set(text) <= set(".…-_ ") or text.lower() in {"string", "n/a", "todo", "tbd"}:
        raise ValueError(f"placeholder value {value!r}; write real text")
    return text


class GoalIntake(BaseModel):
    """Structured goal (G1). The LLM only points to amounts; code checks and reads them."""

    title: str = Field(description="Short title of the goal, in the user's language")
    goal_type: Literal["purchase", "saving", "research", "other"]
    deadline: str | None = Field(description="Deadline exactly as the user said it, or null")
    language: str = Field(description="Language of the user's words as a code such as en-IN or hi-IN")
    missing_facts: list[str] = Field(description="Facts the user did not give that the goal needs")
    price_text: str | None = Field(
        default=None,
        description="The user's words that state the price, copied exactly, or null if not said")
    saved_text: str | None = Field(
        default=None,
        description="The user's words that state money already saved, copied exactly, or null")

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        return _real_text(v)

    @field_validator("language")
    @classmethod
    def _language(cls, v: str) -> str:
        if not LANGUAGE.match(v):
            raise ValueError("language must look like en-IN or hi-IN")
        return v


class PlannedTask(BaseModel):
    id: str = Field(description="Short unique id such as t1")
    title: str = Field(description="What the task does, in plain words")
    tool: str = Field(description="Exactly one tool name from the tool list")
    args: str = Field(description='Tool arguments as a JSON object in a string. Use "{}"')
    depends_on: list[str] = Field(description="Ids of tasks that must finish first")
    done_when: str = Field(description="The condition that makes this task done")

    @field_validator("id", "title", "tool", "done_when")
    @classmethod
    def _text(cls, v: str) -> str:
        return _real_text(v)


class PlannerReply(BaseModel):
    can_do: list[str] = Field(description="Parts of the goal the tools can do")
    cannot_do: list[str] = Field(description="Parts of the goal no tool can do")
    tasks: list[PlannedTask] = Field(description="2 to 7 tasks, or none if no tool fits the goal")


class SummaryReply(BaseModel):
    text: str = Field(description="The summary, with {placeholders} instead of any number")
