"""Festival alert and spending nudge over HTTP. Code only: no model call, so no daily limit.

The statement is read and redacted as for money goals, used for one request and dropped.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.config import Settings
from app.features import features
from app.festivals import WINDOW_DAYS, catalogue, festival_alerts, festival_keys
from app.limits import IST
from app.nudge import THRESHOLD, nudges
from app.statement import StatementError, Transaction, read_statement


def _amount(value: str, what: str) -> Decimal:
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        raise HTTPException(400, f"{what} must be a number of rupees.") from None
    if not amount.is_finite() or amount < 0 or amount > Decimal("100000000"):
        raise HTTPException(400, f"{what} must be between ₹0 and ₹10,00,00,000.")
    return amount


def _chosen(festivals: str) -> list[str]:
    keys = list(dict.fromkeys(k.strip() for k in festivals.split(",") if k.strip()))
    if unknown := [k for k in keys if k not in festival_keys()]:
        raise HTTPException(400, f"Unknown festival: {', '.join(unknown)}. Choose from {', '.join(festival_keys())}.")
    return keys


def alerts_router(*, settings: Settings, read_upload: Callable[[UploadFile], Awaitable[bytes]],
                  sample: Path, now: Callable[[], datetime] | None = None) -> APIRouter:
    clock = now or (lambda: datetime.now(UTC))
    router = APIRouter()

    def today() -> date:
        return clock().astimezone(IST).date()

    def require(name: str) -> None:
        if not features(settings).get(name):
            raise HTTPException(503, "This feature is turned off.")

    async def statement(file: UploadFile | None, use_sample: bool) -> list[Transaction]:
        if use_sample == (file is not None):
            raise HTTPException(400, 'Attach a CSV, or choose "Try the sample".')
        data = sample.read_bytes() if use_sample else await read_upload(file)
        try:
            return read_statement(data)  # redacted as it is read
        except StatementError as exc:
            raise HTTPException(400, f"Can't read the statement: {exc}") from None
        finally:
            del data  # the upload is not kept

    @router.get("/api/festivals")
    async def list_festivals() -> dict:
        require("festival")
        return {"festivals": catalogue(today()), "window_days": WINDOW_DAYS,
                "choose": "Choose the festivals that matter to you. We don't assume any."}

    @router.post("/api/festivals/alerts")
    async def alerts(file: UploadFile | None = File(None), use_sample: bool = Form(False),
                     festivals: str = Form(""), monthly_saving: str | None = Form(None),
                     budgets: str = Form("{}")) -> dict:
        require("festival")
        chosen = _chosen(festivals)
        if not chosen:
            raise HTTPException(400, "Choose which festivals matter to you first.")
        saving = None if monthly_saving in (None, "") else _amount(monthly_saving, "The monthly saving")
        try:
            raw = json.loads(budgets or "{}")
            if not isinstance(raw, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(400, 'Budgets must look like {"diwali": 5000}.') from None
        _chosen(",".join(raw))  # every budget names a known festival
        plans = {k: _amount(v, f"The budget for {k}") for k, v in raw.items() if k in chosen}
        txs = await statement(file, use_sample)
        day = today()
        return {"today": day.isoformat(), "window_days": WINDOW_DAYS,
                "alerts": festival_alerts(txs, chosen, day, saving, plans)}

    @router.post("/api/nudge")
    async def nudge(file: UploadFile | None = File(None), use_sample: bool = Form(False),
                    festivals: str = Form("")) -> dict:
        require("nudge")
        chosen = _chosen(festivals)
        txs = await statement(file, use_sample)
        return {"threshold_percent": int(THRESHOLD * 100), **nudges(txs, chosen)}

    return router
