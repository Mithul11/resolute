"""Hear a finished money run: GET /api/goals/{id}/listen gives its summary as an MP3.

The browser sends only the run's id. What is read aloud is always the summary the run
saved, whose numbers code filled in, so nobody can have other text spoken at our cost.
Each run is spoken once per language and then kept, so replays cost nothing. Only a
counted run has a summary, so the daily run limits also limit the speech.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Response

from app.bulbul import SpeechError, speak
from app.db import Store
from app.sarvam import SarvamError


def listen_router(*, store: Store, llm: Any, goal_or_404: Callable[[str], dict],
                  saved_state: Callable[[str], Awaitable[dict]]) -> APIRouter:
    router = APIRouter()
    locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    @router.get("/api/goals/{gid}/listen")
    async def listen(gid: str) -> Response:
        goal = goal_or_404(gid)
        values = await saved_state(gid) if goal["status"] == "done" else {}
        summary = values.get("summary")
        if not summary:
            raise HTTPException(409, "There is no finished result to read aloud.")
        name = f"summary-{summary['language']}.mp3"
        async with locks[gid]:  # two quick presses must not pay twice
            row = store.artifact(gid, name)
            if row is None:
                try:
                    audio = await speak(llm, summary["text"], summary["language"])
                except (SarvamError, SpeechError):
                    raise HTTPException(503, "The result can't be read aloud just now. "
                                             "Try again, or read it on the screen.") from None
                store.save_artifact(gid, next(iter(values["tasks"])), name, "audio/mpeg", audio)
            else:
                audio = row["content"]
        return Response(audio, media_type="audio/mpeg")

    return router
