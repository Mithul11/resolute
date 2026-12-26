"""Task sheet: Sarvam Document AI reads an assignment sheet; code reads the date.

Document AI fills a fixed schema: title, due_date (exactly as printed) and
required_items. A value it can't find stays null. Code then reads the printed date (and
checks a printed weekday against it), and the person confirms the title and the date
before anything is planned. The file is used for this one request and never stored.
Bank statements never come here: they are CSV files read by code alone.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from app.duedate import WEEKDAYS, read_due
from app.sarvam import SarvamError

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 10  # Document AI costs ₹1 a page
MAX_ITEMS = 20
TERMINAL = ("completed", "partially_completed", "failed", "rejected")
SCHEMA = {"type": "object", "properties": {
    "title": {"type": "string", "description": "Title of the assignment or task"},
    "due_date": {"type": "string", "description": "The due date exactly as printed"},
    "required_items": {"type": "array", "items": {"type": "string"},
                       "description": "Each item the work must include"},
}}
KINDS = ((b"%PDF-", "application/pdf", "sheet.pdf"), (b"\xff\xd8\xff", "image/jpeg", "sheet.jpg"),
         (b"\x89PNG\r\n\x1a\n", "image/png", "sheet.png"))
PAGE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


class TaskSheetError(ValueError):
    """The sheet can't be read. The message is safe to show."""


@dataclass
class TaskSheet:
    title: str | None
    due_date_printed: str | None
    due_date: str | None  # read by code from the printed date; the person confirms it
    required_items: list[str]
    confidence: dict[str, Any]
    pages: int | None
    status: str
    seconds: float
    confirm: bool = True
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_file(data: bytes) -> tuple[str, str]:
    """(content type, file name to send) for a PDF, JPEG or PNG, else TaskSheetError."""
    if not data:
        raise TaskSheetError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise TaskSheetError("The file is over 5 MB.")
    kind = next(((t, n) for magic, t, n in KINDS if data.startswith(magic)), None)
    if kind is None:
        raise TaskSheetError("Please upload the task sheet as a PDF, JPEG or PNG.")
    if kind[0] == "application/pdf" and len(PAGE.findall(data)) > MAX_PAGES:
        raise TaskSheetError(f"The PDF has over {MAX_PAGES} pages. Upload just the task sheet.")
    return kind


def _text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.split())[:limit]


def _weekday_note(printed: str, due: date) -> str | None:
    words = printed.casefold()
    for weekday, names in WEEKDAYS.items():
        if any(re.search(rf"\b{re.escape(n)}\b", words) for n in names if n.isascii()):
            if weekday != due.weekday():
                return (f'The sheet says "{printed}", but {due.strftime("%d %B %Y").lstrip("0")} is a '
                        f'{due.strftime("%A")}. Please check the date.')
            return None
    return None


def read_result(body: dict[str, Any], today: date) -> dict[str, Any]:
    """Code's reading of Document AI's result. Missing values stay null."""
    result = body.get("result") if isinstance(body.get("result"), dict) else {}
    notes: list[str] = []
    title = _text(result.get("title"), 200)
    printed = _text(result.get("due_date"), 100)
    raw_items = result.get("required_items") if isinstance(result.get("required_items"), list) else []
    items = [t for t in (_text(i, 200) for i in raw_items) if t][:MAX_ITEMS]
    due = read_due(printed, today) if printed else None
    if printed and due is None:
        notes.append(f'Code couldn\'t read a date from today onwards in "{printed}". Please pick the date.')
    elif printed and due and (warning := _weekday_note(printed, due)):
        notes.append(warning)
    if title is None:
        notes.append("No title was found. Please type one.")
    annotations = body.get("annotations") if isinstance(body.get("annotations"), dict) else {}

    def conf(key: str) -> float | None:
        a = annotations.get(key)
        a = a[0] if isinstance(a, list) and a else a
        return a.get("confidence") if isinstance(a, dict) else None

    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    return {"title": title, "due_date_printed": printed, "due_date": due and due.isoformat(),
            "required_items": items, "pages": usage.get("pages_processed"), "notes": notes,
            "confidence": {k: conf(k) for k in ("title", "due_date", "required_items")}}


async def read_sheet(client: Any, data: bytes, today: date, *, poll_seconds: float = 2.0,
                     max_wait: float = 90.0) -> TaskSheet:
    content_type, name = check_file(data)
    start = time.perf_counter()
    try:
        job = await client.post("/doc-ai/v1/job/extract", files={"file": (name, data, content_type)},
                                data={"schema": json.dumps(SCHEMA), "language": "en-IN"})
        job_id = job.get("job_id")
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", job_id):
            raise TaskSheetError("Document AI didn't start a job. Try again, or type the task.")
        status = job.get("status")
        while status not in TERMINAL:
            if time.perf_counter() - start > max_wait:
                raise TaskSheetError("Reading the sheet took too long. Try again, or type the task.")
            status = (await client.get(f"/doc-ai/v1/job/{job_id}/status")).get("status")
            if status not in TERMINAL:
                await asyncio.sleep(poll_seconds)
        if status in ("failed", "rejected"):
            raise TaskSheetError(f"Document AI could not read this sheet ({status}). Try a clearer copy, or type it.")
        body = await client.get(f"/doc-ai/v1/job/{job_id}/results")
    except SarvamError:
        raise TaskSheetError("We couldn't read the sheet just now. Try again, or type the task.") from None
    read = read_result(body, today)
    if status == "partially_completed":
        read["notes"].append("Only part of the sheet could be read. Check the details.")
    return TaskSheet(title=read["title"], due_date_printed=read["due_date_printed"], due_date=read["due_date"],
                     required_items=read["required_items"], confidence=read["confidence"], pages=read["pages"],
                     status=status, seconds=round(time.perf_counter() - start, 2), notes=read["notes"])
