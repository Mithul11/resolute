"""Bulbul: the final summary read aloud, as an MP3 file (SRS G14).

Sarvam docs (read 25 Dec 2026): POST /text-to-speech with text (at most 2,500
characters), language_code (11 languages), model, speaker, output_audio_codec.
We use bulbul:v3 with the speaker "priya", which the docs list for that model.
The reply's `audios` holds base64 audio; each item is a string on the API page
and {"audio": ...} on the errors page, so both are accepted.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

from app.mayura import LANGUAGES  # the same 11 languages

MAX_CHARS = 2500
MODEL, SPEAKER = "bulbul:v3", "priya"
FILENAME = "resolute-summary.mp3"
SENTENCE_END = re.compile(r"[.!?।]\s")


class SpeechError(ValueError):
    """The summary can't be read aloud. The message is safe to show."""


def fit(text: str) -> str:
    """The text cut to the limit at the end of a sentence, never mid-word."""
    text = text.strip()
    if len(text) <= MAX_CHARS:
        return text
    ends = [m.end() for m in SENTENCE_END.finditer(text[:MAX_CHARS + 1])]
    if not ends:
        raise SpeechError("The summary has no sentence end within 2,500 characters.")
    return text[:ends[-1]].strip()


def _decode(body: dict) -> bytes:
    audios = body.get("audios") or []
    if not audios:
        raise SpeechError("Bulbul returned no audio.")
    first = audios[0]
    encoded = first.get("audio") if isinstance(first, dict) else first
    try:
        data = base64.b64decode(encoded or "", validate=True)
    except (binascii.Error, ValueError):
        raise SpeechError("Bulbul returned audio that is not base64.") from None
    if not data:
        raise SpeechError("Bulbul returned empty audio.")
    return data


async def speak(client: Any, text: str, language: str) -> bytes:
    """MP3 bytes of `text` read aloud. Raises SpeechError or SarvamError."""
    if language not in LANGUAGES:
        raise SpeechError(f"Reading aloud in {language} is not supported.")
    body = await client.post("/text-to-speech", {
        "text": fit(text), "language_code": language, "model": MODEL, "speaker": SPEAKER,
        "output_audio_codec": "mp3"})
    return _decode(body)
