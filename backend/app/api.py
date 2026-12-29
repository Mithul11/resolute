"""The web API (SRS section 10): one origin, no login, no CORS.

- A run is reached only through its goal id, a random UUID. There is no list of runs.
- Keys stay on the server: the browser only ever talks to these routes.
- Daily limits per visitor, per network and for the whole app (app/limits.py).
  When one is reached, starting a goal says so and points to the saved run.
- Uploads are read once, redacted as they are read, and never stored. Only the
  redacted transactions live in the run's checkpoint, so it can continue.
- Every event is saved before it is streamed. The stream replays from the database
  after a refresh or reconnect (Last-Event-ID), and runs continue after a restart.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from app.alerts_api import alerts_router
from app.buddy_api import buddy_router
from app.config import Settings
from app.db import UNFINISHED, Store
from app.finance import FLEXIBLE, FinanceError, analyze_spending, cut_limits
from app.graph import ev
from app.limits import Limits, network_key
from app.listen_api import listen_router
from app.runner import LIMIT_STEP, Runner
from app.sarvam import SarvamError
from app.statement import StatementError, read_statement
from app.statement_format import FormatError
from app.tools import Choices
from app.verify import count_data_rows
from app.views import run_view
from app.web import cache_control, client_address, serve_frontend

log = logging.getLogger("resolute.api")

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "statement.csv"
SAVED_RUN = Path(__file__).resolve().parent / "data" / "saved_run.json"
COOKIE = "resolute_visitor"
MAX_UPLOAD, MAX_ROWS, MAX_GOAL = 2 * 1024 * 1024, 5000, 300
POLL_S = 0.5


def _error(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status_code=status)


class Runs:
    """Goals running in the background: at most `parallel` at once, one task per goal."""

    def __init__(self, store: Store, parallel: int) -> None:
        self.store, self.gate, self.tasks = store, asyncio.Semaphore(parallel), {}

    def busy(self, gid: str) -> bool:
        return gid in self.tasks and not self.tasks[gid].done()

    def launch(self, gid: str, work: Coroutine[Any, Any, Any]) -> None:
        async def guarded() -> None:
            async with self.gate:
                try:
                    await work
                except Exception as exc:  # the run ends with a message; nothing secret is shown
                    safe = str(exc) if isinstance(exc, SarvamError) else type(exc).__name__
                    log.exception("run %s failed", gid)
                    self.store.set_goal(gid, status="error")
                    self.store.add_events(gid, LIMIT_STEP + 1, [ev(
                        "run_finished", status="error", message=f"The run stopped: {safe}.")])
        self.tasks[gid] = asyncio.create_task(guarded())


def preview(data: bytes) -> dict:
    """What Home needs to offer cuts: code-calculated totals. Nothing is stored."""
    txs = read_statement(data)
    try:
        s = analyze_spending(txs)
    except FinanceError as exc:
        raise StatementError(f"{exc} It should cover a whole month, from the first week to the last.") from None
    limits = cut_limits(s.monthly_by_category, [])
    return {  # money as exact strings, as in every other reply
        "transactions": len(txs), "months": s.full_months,
        "monthly_income": str(s.monthly_income), "monthly_spend": str(s.monthly_spend),
        "monthly_surplus": str(s.monthly_surplus),
        "cuts": [{"category": c, "monthly": str(s.monthly_by_category[c]), "max_cut": str(limits[c])}
                 for c in FLEXIBLE if c in limits and s.monthly_by_category[c] > 0],
        "subscriptions": [{"merchant": r.merchant, "monthly": str(r.amount)} for r in s.recurring_subscriptions],
    }


def _choices(cuts_json: str, unused: str, info: dict) -> Choices:
    try:
        raw = json.loads(cuts_json or "{}")
        cuts = {str(k): Decimal(str(v)) for k, v in dict(raw).items()}
    except (ValueError, TypeError, InvalidOperation):
        raise HTTPException(400, 'Cuts must look like {"Food delivery": 2500}.') from None
    allowed = {c["category"]: Decimal(c["max_cut"]) for c in info["cuts"]}
    for name, amount in cuts.items():
        if name not in allowed:
            raise HTTPException(400, f"{name} can't be cut: choose from {', '.join(allowed) or 'none'}.")
        if not amount.is_finite() or amount < 0 or amount > allowed[name]:
            raise HTTPException(400, f"A cut to {name} must be between ₹0 and ₹{allowed[name]:,.0f} (70%).")
    found = {s["merchant"] for s in info["subscriptions"]}
    names = [u.strip().upper() for u in unused.split(",") if u.strip()]
    if unknown := [u for u in names if u not in found]:
        raise HTTPException(400, f"No subscription called {', '.join(unknown)} was found in the statement.")
    return Choices(cuts=cuts, unused=names)


async def _read_upload(file: UploadFile) -> bytes:
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(400, "Please attach a CSV file.")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "The file is over 2 MB.")
    try:
        rows = count_data_rows(data)
    except FormatError:
        return data  # reading it gives the full message
    if rows > MAX_ROWS:
        raise HTTPException(413, f"The file has over {MAX_ROWS:,} rows.")
    return data


def create_app(*, settings: Settings, store: Store, saver: Any, llm: Any, search: Any,
               sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
               now: Callable[[], datetime] | None = None, resume: bool = True,
               web: Path | None = None, researcher: Any = None) -> FastAPI:
    runs = Runs(store, settings.max_parallel_runs)
    limits = Limits(store.engine, visitor=settings.visitor_daily_limit,
                    network=settings.network_daily_limit, app=settings.app_daily_limit,
                    **({"now": now} if now else {}))
    secret = settings.session_secret.get_secret_value() or uuid4().hex

    def runner(gid: str | None = None) -> Runner:
        return Runner(llm, store=store, checkpointer=saver, goal_id=gid, sleep=sleep, search=search, now=now)

    async def resume_runs() -> None:
        """After a restart: carry on every run that was cut off. Paused runs keep waiting."""
        for gid in store.unfinished_goals():
            r = runner(gid)
            state = await r.load()
            if state == "unfinished":
                runs.launch(gid, r.continue_run())
            elif state == "finished":
                store.set_goal(gid, status=r.result.get("status", "error"))
            elif state == "missing":
                store.set_goal(gid, status="error")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if resume:
            await resume_runs()
        yield

    api = FastAPI(title="Resolute", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @api.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"  # the goal id must not leak to price links
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):  # no proxy may keep one visitor's reply for another
            response.headers["Cache-Control"] = "no-store"
        elif response.status_code == 200 and (cache := cache_control(request.url.path)):
            response.headers["Cache-Control"] = cache
        return response

    def visitor(request: Request, response: Response) -> str:
        vid = request.cookies.get(COOKIE, "")
        if len(vid) != 36:
            vid = str(uuid4())
            https = request.url.scheme == "https" or (
                settings.trust_proxy and request.headers.get("x-forwarded-proto") == "https")
            response.set_cookie(COOKIE, vid, max_age=365 * 86400, httponly=True, samesite="lax", secure=https)
        return vid

    def address(request: Request) -> str:
        return client_address(request, settings.trust_proxy, settings.origin_secret.get_secret_value())

    def goal_or_404(gid: str) -> dict:
        goal = store.goal(gid) if len(gid) == 36 else None
        if goal is None:
            raise HTTPException(404, "No run with that id.")
        return goal

    api.include_router(buddy_router(settings=settings, engine=store.engine, llm=llm, visitor=visitor,
                                    address=address, secret=secret, now=now, researcher=researcher))
    api.include_router(alerts_router(settings=settings, read_upload=_read_upload, sample=SAMPLE, now=now))

    async def saved_state(gid: str) -> dict:
        snap = await runner(gid).graph.aget_state({"configurable": {"thread_id": gid}})
        return snap.values or {}

    api.include_router(listen_router(store=store, llm=llm, goal_or_404=goal_or_404, saved_state=saved_state))

    @api.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return _error(exc.status_code, str(exc.detail))

    @api.get("/api/health")
    async def health() -> dict:
        commit = os.environ.get("RENDER_GIT_COMMIT", "")  # Render sets it: which version is live
        return {"ok": True, "version": commit[:7]} if commit else {"ok": True}

    @api.get("/api/sample")
    async def sample() -> dict:
        return preview(SAMPLE.read_bytes())

    @api.post("/api/statements")
    async def statement(file: UploadFile = File(...)) -> dict:
        try:
            return preview(await _read_upload(file))
        except StatementError as exc:
            raise HTTPException(400, f"Can't read the statement: {exc}") from None

    @api.post("/api/goals", status_code=201)
    async def start(request: Request, response: Response, goal: str = Form(...),
                    file: UploadFile | None = File(None), use_sample: bool = Form(False),
                    cuts: str = Form("{}"), unused: str = Form(""),
                    break_search: bool = Form(False)):
        text = goal.strip()
        if not text or len(text) > MAX_GOAL:
            raise HTTPException(400, f"Say your goal in 1 to {MAX_GOAL} characters.")
        if use_sample == (file is not None):
            raise HTTPException(400, 'Attach a CSV, or choose "Try the sample".')
        data = SAMPLE.read_bytes() if use_sample else await _read_upload(file)
        try:
            info = preview(data)
        except StatementError as exc:
            raise HTTPException(400, f"Can't read the statement: {exc}") from None
        choices = _choices(cuts, unused, info)
        vid = visitor(request, response)
        refused = limits.try_use(vid, network_key(address(request), secret))
        if refused:
            return _error(429, refused, saved_run="/api/saved-run")
        store.ensure_session(vid)
        r = runner()
        state = r.prepare(text, data, choices, vid, break_search=break_search)
        del data  # the upload is not kept; only redacted transactions are in the run's state
        runs.launch(r.goal_id, r.drive(state))
        return {"id": r.goal_id}

    @api.get("/api/goals/{gid}")
    async def view(gid: str) -> dict:
        goal = goal_or_404(gid)
        snap = await runner(gid).graph.aget_state({"configurable": {"thread_id": gid}})
        awaiting = snap.interrupts[0].value if snap.interrupts else None
        return run_view(goal, snap.values or {}, awaiting, runs.busy(gid))

    @api.post("/api/goals/{gid}/reply")
    async def reply(gid: str, body: dict) -> dict:
        goal_or_404(gid)
        if runs.busy(gid):
            raise HTTPException(409, "The run is still working. Wait for its question.")
        r = runner(gid)
        if await r.load() != "awaiting":
            raise HTTPException(409, "The run isn't waiting for an answer.")
        kind = r.awaiting.get("kind", "plan")
        if kind in ("plan", "release") and isinstance(body.get("approve"), bool):
            value: dict = {"approve": body["approve"]}
        elif kind == "price" and isinstance(body.get("price"), str) and len(body["price"]) <= 40:
            value = {"price": body["price"]}
        else:
            raise HTTPException(400, 'Answer with {"approve": true or false}, or {"price": "..."} '
                                     "when asked for a price.")
        runs.launch(gid, r.answer(value))
        return {"ok": True}

    @api.get("/api/goals/{gid}/events")
    async def stream(gid: str, request: Request):
        goal_or_404(gid)
        try:
            last = int(request.headers.get("last-event-id") or 0)
        except ValueError:
            last = 0

        async def events():
            nonlocal last
            told_waiting = False
            while not await request.is_disconnected():
                for e in store.events(gid):
                    if e["id"] > last:
                        last, told_waiting = e["id"], False
                        yield {"id": str(e["id"]),
                               "data": json.dumps({"type": e["type"], "data": e["data"]},
                                                  ensure_ascii=False, default=str)}
                status = (store.goal(gid) or {}).get("status")
                if status not in UNFINISHED and not runs.busy(gid):
                    yield {"event": "end", "data": status or "error"}
                    return
                if status == "awaiting_approval" and not runs.busy(gid) and not told_waiting:
                    told_waiting = True  # once per pause; the screen then asks the user
                    yield {"event": "waiting", "data": "awaiting_approval"}
                await asyncio.sleep(POLL_S)
        return EventSourceResponse(events(), ping=15)

    @api.get("/api/goals/{gid}/files/{filename}")
    async def download(gid: str, filename: str) -> Response:
        goal_or_404(gid)
        row = store.artifact(gid, filename)
        if row is None:
            raise HTTPException(404, "That file was not released.")
        return Response(row["content"], media_type=row["mime"],
                        headers={"Content-Disposition": f'attachment; filename="{row["filename"]}"'})

    @api.get("/api/saved-run")
    async def saved_run() -> dict:
        if not SAVED_RUN.exists():
            raise HTTPException(404, "There is no saved run yet.")
        return json.loads(SAVED_RUN.read_text(encoding="utf-8")) | {"saved": True}

    if web:
        serve_frontend(api, web)  # last, so every API route above wins
    api.state.runs = runs
    return api
