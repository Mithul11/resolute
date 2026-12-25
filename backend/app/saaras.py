"""Saaras: a short recording of the goal to text (SRS G13).

Sarvam docs (read 25 Dec 2026): POST /speech-to-text, multipart `file`, model
saaras:v4, mode transcribe, language_code "unknown" to auto-detect. The REST API
takes at most 30 seconds; we allow 28. The reply has `transcript` and
`language_code` (null if no language was detected).

Code measures the length before sending: WAV with the standard library, MP4/M4A
from its header. Other formats are refused, because their length can't be
checked without another library. The user must see and confirm the text before
any run starts; this module never starts one.
"""

from __future__ import annotations

import io
import struct
import wave
from typing import Any

from pydantic import BaseModel

MAX_SECONDS = 28.0
MAX_BYTES = 8 * 1024 * 1024
MODEL = "saaras:v4"
FORMATS = "WAV or M4A/MP4"


class VoiceError(ValueError):
    """The recording can't be used. The message is safe to show."""


class Transcript(BaseModel):
    text: str
    language_code: str | None  # as Sarvam detected it, such as "hi-IN"
    seconds: float


def _wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / float(w.getframerate())


def _mp4_seconds(data: bytes) -> float | None:
    """Length from the movie header box (moov/mvhd) of an MP4 or M4A file."""
    def boxes(start: int, end: int):
        i = start
        while i + 8 <= end:
            size, kind = struct.unpack(">I4s", data[i:i + 8])
            header = 8
            if size == 1 and i + 16 <= end:
                size, header = struct.unpack(">Q", data[i + 8:i + 16])[0], 16
            elif size == 0:
                size = end - i
            if size < header:
                return
            yield kind, i + header, min(i + size, end)
            i += size

    for kind, body, end in boxes(0, len(data)):
        if kind != b"moov":
            continue
        for inner, ibody, _ in boxes(body, end):
            if inner != b"mvhd":
                continue
            version = data[ibody]
            if version == 1:
                scale, duration = struct.unpack(">IQ", data[ibody + 20:ibody + 32])
            else:
                scale, duration = struct.unpack(">II", data[ibody + 12:ibody + 20])
            return duration / scale if scale else None
    return None


def audio_seconds(data: bytes) -> float:
    """The recording's length in seconds, measured by code. Raises VoiceError."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        try:
            return _wav_seconds(data)
        except (wave.Error, EOFError, ZeroDivisionError) as exc:
            raise VoiceError(f"The WAV file can't be read ({exc}).") from None
    if data[4:8] == b"ftyp":
        try:
            seconds = _mp4_seconds(data)
        except struct.error:
            seconds = None
        if seconds is None:
            raise VoiceError("The M4A/MP4 file has no length in its header.")
        return seconds
    raise VoiceError(f"Please record as {FORMATS}: other formats can't be checked for length.")


def check_recording(data: bytes) -> float:
    if not data:
        raise VoiceError("The recording is empty.")
    if len(data) > MAX_BYTES:
        raise VoiceError("The recording is too large (over 8 MB).")
    seconds = audio_seconds(data)
    if seconds > MAX_SECONDS:
        raise VoiceError(f"The recording is {seconds:.0f} seconds long; the limit is "
                         f"{MAX_SECONDS:.0f} seconds. Please record a shorter one.")
    if seconds <= 0:
        raise VoiceError("The recording has no sound.")
    return seconds


async def transcribe(client: Any, data: bytes, filename: str) -> Transcript:
    """Check the length, then send it to Saaras. Raises VoiceError or SarvamError."""
    seconds = check_recording(data)
    body = await client.post("/speech-to-text", files={"file": (filename, data)},
                             data={"model": MODEL, "mode": "transcribe", "language_code": "unknown"})
    text = (body.get("transcript") or "").strip()
    if not text:
        raise VoiceError("No words were heard in the recording.")
    return Transcript(text=text, language_code=body.get("language_code"), seconds=seconds)
