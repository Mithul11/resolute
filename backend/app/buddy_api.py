"""The "get it done" buddy over HTTP: features, speak your mind, sort, task plan, check-in and task sheet.

Each call that reaches Sarvam is counted against the daily limits (the same numbers
as money goals, counted separately per feature). Nothing here is stored: the
recording and the text are used for one request and dropped.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine

from app.checkin import MAX_REASON, next_step, smaller_step
from app.config import Settings
from app.duedate import read_due
from app.features import features
from app.limits import IST, Limits, network_key
from app.mind import MAX_TEXT, NOTES_PRIVACY, MindError, from_text, from_voice
from app.research import ResearchError
from app.saaras import MAX_BYTES, VoiceError, transcribe
from app.sarvam import SarvamError
from app.sort import MAX_ITEMS, sort_items
from app.taskplan import check_steps, make_plan, plan_ics, place
from app.tasksheet import MAX_BYTES as SHEET_BYTES
from app.tasksheet import MAX_ITEMS as SHEET_ITEMS
from app.tasksheet import TaskSheetError, check_file, read_sheet


class SortItem(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=200)
    due_words: str | None = Field(default=None, max_length=100)


class SortRequest(BaseModel):
    items: list[SortItem] = Field(min_length=1, max_length=MAX_ITEMS)
    context: str | None = Field(default=None, max_length=MAX_TEXT)  # the sentence heard or typed


class PlanRequest(BaseModel):
    task: str = Field(min_length=1, max_length=200)
    due_words: str | None = Field(default=None, max_length=100)
    due_date: date | None = None  # the date the user confirmed; wins over due_words
    # what the work must include, such as a task sheet's required_items (sent to the model as data)
    required_items: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=SHEET_ITEMS)


class CalendarStep(BaseModel):
    n: int = Field(ge=1, le=5)
    text: str = Field(min_length=1, max_length=200)
    minutes: int
    type: str
    day: date


class CalendarRequest(BaseModel):
    task: str = Field(min_length=1, max_length=200)
    steps: list[CalendarStep] = Field(min_length=1, max_length=5)
    due_date: date | None = None


class CheckStep(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    minutes: int = Field(ge=1, le=60)


class CheckinRequest(BaseModel):
    task: str = Field(min_length=1, max_length=200)
    steps: list[CheckStep] = Field(min_length=1, max_length=5)
    current: int = Field(ge=1, le=5)  # the step the check-in is about, counted from 1
    status: Literal["done", "stuck"]
    reason: str | None = Field(default=None, max_length=MAX_REASON)  # typed, or heard and confirmed


class ResearchRequest(BaseModel):
    task: str = Field(min_length=1, max_length=200)
    step: str = Field(min_length=1, max_length=200)


def buddy_router(*, settings: Settings, engine: Engine, llm: Any,
                 visitor: Callable[[Request, Response], str], address: Callable[[Request], str],
                 secret: str, now: Callable[[], datetime] | None = None,
                 researcher: Any = None) -> APIRouter:
    clock = now or (lambda: datetime.now(UTC))
    counts = {scope: Limits(engine, visitor=settings.visitor_daily_limit, network=settings.network_daily_limit,
                            app=settings.app_daily_limit, now=clock, scope=scope, what=what)
              for scope, what in (("speak", "recordings or notes"), ("sort", "sorts"), ("plan", "plans"),
                                       ("checkin", "check-ins"), ("tasksheet", "task sheets"))}
    counts["research"] = Limits(engine, visitor=settings.research_visitor_daily_limit,
                                network=settings.research_network_daily_limit,
                                app=settings.research_app_daily_limit, now=clock,
                                scope="research", what="look-ups")
    if settings.research_visitor_daily_limit == 1:
        counts["research"].messages["visitor"] = ("You've used today's look-up. You can do another after "
                                                  "midnight India time.")
    router = APIRouter()

    def available() -> dict[str, bool]:
        on = features(settings)
        return {**on, "research": on["research"] and researcher is not None}

    def today() -> date:
        return clock().astimezone(IST).date()

    def require(name: str) -> None:
        if not available().get(name):
            raise HTTPException(503, "This feature is turned off.")

    def count(scope: str, request: Request, response: Response) -> JSONResponse | None:
        refused = counts[scope].try_use(visitor(request, response), network_key(address(request), secret))
        return JSONResponse({"error": refused}, status_code=429) if refused else None

    @router.get("/api/features")
    async def get_features() -> dict:
        return {"features": available(), "prism_threshold": settings.prism_threshold,
                "notes_privacy": NOTES_PRIVACY}  # the Home screen shows this text as it is

    @router.post("/api/mind")
    async def mind(request: Request, response: Response, audio: UploadFile | None = File(None),
                   text: str | None = Form(None)):
        require("speak")
        if (audio is None) == (text is None):
            raise HTTPException(400, "Send a recording or text, not both.")
        data = b""
        if audio is not None:
            data = await audio.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise HTTPException(413, "The recording is over 8 MB.")
        elif not text.strip() or len(text.strip()) > MAX_TEXT:
            raise HTTPException(400, f"Write 1 to {MAX_TEXT} characters.")
        if refused := count("speak", request, response):
            return refused
        try:
            result = await (from_voice(llm, data, audio.filename or "mind.wav") if audio is not None
                            else from_text(llm, text))
        except MindError as exc:
            raise HTTPException(422, str(exc)) from None
        finally:
            del data  # the recording is not kept
        return result.to_dict()

    @router.post("/api/sort")
    async def sort(body: SortRequest, request: Request, response: Response):
        require("sort")
        if refused := count("sort", request, response):
            return refused
        items, note = await sort_items(llm, [i.model_dump() for i in body.items], settings.prism_threshold,
                                       body.context)
        return {"items": items, "threshold": settings.prism_threshold, "note": note}

    @router.post("/api/plan")
    async def plan(body: PlanRequest, request: Request, response: Response):
        require("task_plan")
        day = today()
        due, source = body.due_date, "you"
        if due is None:
            due, source = read_due(body.due_words, day), "read from your words"
        if due is not None and due < day:
            raise HTTPException(400, "The due date is in the past. Pick today or a later date.")
        if refused := count("plan", request, response):
            return refused
        result = await make_plan(llm, body.task, due=due, today=day, per_day=settings.plan_minutes_per_day,
                                 rescue_model=settings.rescue_model, force_rescue=settings.force_rescue,
                                 required_items=body.required_items)
        out = result.to_dict()
        out["required_items"] = body.required_items
        out["due_date_source"] = source if due is not None else None
        out["confirm_due_date"] = body.due_date is None  # code read it (or found none): the user confirms
        return out

    @router.post("/api/plan/calendar")
    async def calendar(body: CalendarRequest):
        require("task_plan")
        steps = [s.model_dump(mode="json") for s in body.steps]
        if [s["n"] for s in steps] != list(range(1, len(steps) + 1)):
            raise HTTPException(400, "Steps must be numbered 1, 2, 3... in order.")
        start = date.fromisoformat(steps[0]["day"])
        reason = check_steps(steps, today=start, due=body.due_date, per_day=settings.plan_minutes_per_day)
        if reason is None and [s["day"] for s in steps] != place(steps, start, settings.plan_minutes_per_day):
            reason = "the days don't match the plan code made"
        if reason:
            raise HTTPException(400, f"This plan wasn't made by Resolute: {reason}.")
        ics = plan_ics(body.task, steps, clock())
        return Response(ics, media_type="text/calendar",
                        headers={"Content-Disposition": 'attachment; filename="resolute-plan.ics"'})

    @router.post("/api/checkin")
    async def checkin(body: CheckinRequest, request: Request, response: Response):
        require("check_in")
        if body.current > len(body.steps):
            raise HTTPException(400, f"There is no step {body.current}; the plan has {len(body.steps)}.")
        steps = [s.model_dump() for s in body.steps]
        if body.status == "done":
            return {"status": "done", **next_step(steps, body.current)}  # code only: no model call
        if refused := count("checkin", request, response):
            return refused
        result = await smaller_step(llm, body.task, steps[body.current - 1], body.reason)
        return {"status": "stuck", "current": body.current, **result.to_dict()}

    @router.post("/api/checkin/hear")
    async def checkin_hear(request: Request, response: Response, audio: UploadFile = File(...)):
        """Why they are stuck, spoken: Saaras writes it down; the person confirms it before /api/checkin."""
        require("check_in")
        data = await audio.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "The recording is over 8 MB.")
        if refused := count("checkin", request, response):
            return refused
        try:
            heard = await transcribe(llm, data, audio.filename or "stuck.wav")
        except VoiceError as exc:
            raise HTTPException(422, str(exc)) from None
        except SarvamError:
            raise HTTPException(422, "We couldn't hear that just now. Try again, or type it.") from None
        finally:
            del data  # the recording is not kept
        return {"heard": heard.text[:MAX_REASON], "language": heard.language_code, "confirm": True}

    @router.post("/api/research")
    async def research(body: ResearchRequest, request: Request, response: Response):
        """A Managed Agent does one "look it up" step; code checks each note's link and numbers."""
        require("research")
        if refused := count("research", request, response):
            return refused
        try:
            result = await researcher.look_up(body.task, body.step)
        except ResearchError as exc:
            raise HTTPException(502, str(exc)) from None
        return result.to_dict()

    @router.post("/api/tasksheet")
    async def tasksheet(request: Request, response: Response, file: UploadFile = File(...)):
        """Document AI reads the sheet; code reads the date; the person confirms, then plans."""
        require("task_sheet")
        data = await file.read(SHEET_BYTES + 1)
        try:
            check_file(data)  # type, size and pages, before anything is counted or sent
            if refused := count("tasksheet", request, response):
                return refused
            result = await read_sheet(llm, data, today())
        except TaskSheetError as exc:
            status = 413 if "over 5 MB" in str(exc) else 422
            raise HTTPException(status, str(exc)) from None
        finally:
            del data  # the file is not kept
        return result.to_dict()

    return router
