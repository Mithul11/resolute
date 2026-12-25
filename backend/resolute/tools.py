"""The tools a plan may use (SRS section 6). Tools get data from code, never from the
LLM: the statement from the upload, amounts from the user's words, cuts and unused
subscriptions from the user's own choices. The LLM only points to text on web pages."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict

from resolute.agent_models import PricePointers
from resolute.amounts import GoalFacts
from resolute.finance import (
    FLEXIBLE,
    CutError,
    FuturesInput,
    SpendingSummary,
    analyze_spending,
    compare_futures,
    waiting_options,
)
from resolute.reminders import FILENAME, PlanError, build_ics, first_month, savings_plan
from resolute.sarvam import SarvamError, SarvamFatalError
from resolute.search import (
    MAX_RESULTS,
    SearchError,
    build_query,
    choose_shown,
    price_messages,
    product_key,
    read_offer,
    snippets,
)
from resolute.statement import Transaction
from resolute.verify import (
    CheckResult,
    check_analyze_spending,
    check_compare_futures,
    check_cost_of_waiting,
    check_create_reminders,
    check_search_prices,
)


class ToolError(Exception):
    """The tool could not run. The message is safe to show. Not retried."""


class TransientToolError(ToolError):
    """Timeout, 429 or 503: retried at most twice, after 2 s then 4 s (SRS section 8)."""


class FatalToolError(ToolError):
    """Only Sarvam 401, 402 or 403 (bad key, no credits): the whole run stops."""


def error_for_status(status: int, service: str) -> ToolError:
    """The error a tool should raise for an HTTP status from `service`. Only 429 and 503 are
    worth retrying. No tool's own HTTP error stops the run; only Sarvam's key errors do."""
    if status in (429, 503):
        return TransientToolError(f"{service} is busy (HTTP {status}).")
    return ToolError(f"{service} returned HTTP {status}. Retrying can't help.")


class AnalyzeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FuturesArgs(BaseModel):
    """Optional. Any value given must equal the one from the user's words or the default."""

    model_config = ConfigDict(extra="forbid")
    price: Decimal | None = None
    already_saved: Decimal | None = None
    annual_rate_percent: Decimal | None = None
    tenure_months: int | None = None


class Choices(BaseModel):
    """What the user chose: cut amounts per flexible category, and unused subscriptions."""

    cuts: dict[str, Decimal] = {}
    unused: list[str] = []


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RemindersArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class ToolContext:
    """Everything a tool may read. None of it comes from the LLM except `llm` itself."""

    transactions: list[Transaction]
    facts: GoalFacts
    choices: Choices
    inputs: dict[str, dict]  # a needed tool's name -> its verified output
    goal: dict
    goal_id: str
    file_row_count: int = 0
    llm: Any = None
    search: Any = None  # a TavilyClient
    broken_search: bool = False
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    needs: tuple[str, ...] = ()  # tools whose output this one reads
    needs_statement: bool = False
    needs_item: bool = False
    release: bool = False  # the user approves the file before it is released (G7)
    ask_price_on_failure: bool = False  # SRS section 8: ask the user to type a price


TOOLS: dict[str, ToolSpec] = {
    "analyze_spending": ToolSpec(
        "analyze_spending",
        "Reads the attached bank statement: monthly income, spending, surplus, categories "
        "and recurring payments. Args: {}.",
        AnalyzeArgs, needs_statement=True),
    "compare_futures": ToolSpec(
        "compare_futures",
        "Compares three futures for buying the goal: change nothing, cut spending, buy now "
        "on EMI. Needs analyze_spending first. Args: {} (code fills in the amounts).",
        FuturesArgs, needs=("analyze_spending",)),
    "search_prices": ToolSpec(
        "search_prices",
        "Searches current prices online for the item within the user's budget: shop, product, "
        "price and link. Needs nothing first. Args: {}.",
        SearchArgs, needs_item=True, ask_price_on_failure=True),
    "create_reminders": ToolSpec(
        "create_reminders",
        "Makes a calendar file with a saving reminder for each month of the savings plan. "
        "Needs compare_futures first. The user approves the file before it is released. Args: {}.",
        RemindersArgs, needs=("compare_futures",), release=True),
}


def _cuts(choices: Choices) -> dict[str, Decimal]:
    by_lower = {c.lower(): c for c in FLEXIBLE}
    cuts: dict[str, Decimal] = {}
    for name, amount in choices.cuts.items():
        category = by_lower.get(name.strip().lower())
        if category is None:
            raise ToolError(f"'{name}' can't be cut. Flexible categories: {', '.join(FLEXIBLE)}.")
        cuts[category] = amount
    return cuts


def _futures_input(summary: SpendingSummary, facts: GoalFacts, choices: Choices) -> FuturesInput:
    if facts.target is None:
        raise ToolError("The goal has no clear price.")
    found = {r.merchant: r for r in summary.recurring_subscriptions}
    wanted = [u.strip().upper() for u in choices.unused if u.strip()]
    unknown = [u for u in wanted if u not in found]
    if unknown:
        known = ", ".join(sorted(found)) or "none"
        raise ToolError(f"{', '.join(unknown)} is not one of the subscriptions found ({known}).")
    return FuturesInput(
        monthly_surplus=summary.monthly_surplus,
        monthly_by_category=summary.monthly_by_category,
        price=facts.target,
        already_saved=facts.already_saved,
        cuts=_cuts(choices),
        unused_subscriptions=[r for r in summary.recurring_subscriptions if r.merchant in wanted],
        annual_rate_percent=facts.annual_rate_percent,
        tenure_months=facts.tenure_months,
    )


def run_tool(name: str, ctx: ToolContext) -> dict | Awaitable[dict]:
    """Run one tool. search_prices returns a coroutine, the others a dict."""
    if name == "analyze_spending":
        return {"summary": analyze_spending(ctx.transactions).model_dump(mode="json")}
    if name == "compare_futures":
        summary = SpendingSummary.model_validate(ctx.inputs["analyze_spending"]["summary"])
        fin = _futures_input(summary, ctx.facts, ctx.choices)
        try:
            futures = compare_futures(fin)
        except (CutError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return {"input": fin.model_dump(mode="json"), "futures": futures.model_dump(mode="json"),
                "waiting": waiting_options(futures, first_month(ctx.now()))}
    if name == "search_prices":
        return _search_prices(ctx)
    if name == "create_reminders":
        return _reminders(ctx)
    raise ToolError(f"Unknown tool {name}.")


async def _search_prices(ctx: ToolContext) -> dict:
    item, target = ctx.goal.get("item"), ctx.facts.target
    if not item or target is None:
        raise ToolError("The price search needs an item name and your price.")
    query = build_query(item, target)
    try:
        reply = await ctx.search.search(query, broken=ctx.broken_search)
    except SearchError as exc:
        raise (TransientToolError if exc.retry else ToolError)(str(exc)) from None
    checked_at = ctx.now().isoformat()
    results = list(reply.get("results") or [])[:MAX_RESULTS]
    pieces = snippets(results)
    offers: list[dict] = []
    dropped: list[dict] = []
    if pieces:
        try:
            pointers = await ctx.llm.chat_json(price_messages(item, pieces), PricePointers, max_tokens=6000)
        except SarvamFatalError as exc:  # bad Sarvam key or no credits: the run must stop
            raise FatalToolError(str(exc)) from None
        except SarvamError as exc:
            raise ToolError(f"Couldn't read prices from the pages: {exc}") from None
        by_id = {p["id"]: p for p in pieces}
        seen: set[tuple[str, str]] = set()
        for ptr in pointers.offers:  # every pointer is checked by code
            piece = by_id.get(ptr.snippet)
            if piece is None:
                dropped.append({"url": None, "name": ptr.name_text, "reason": "unknown piece"})
                continue
            result = results[piece["result"]]
            offer, why = read_offer(result, ptr.name_text, ptr.price_text, ptr.is_the_item, target)
            if offer is None:
                dropped.append({"url": result.get("url"), "name": ptr.name_text, "reason": why})
                continue
            same_page, same_offer = (offer["url"], product_key(offer["name"])), \
                (product_key(offer["name"]), offer["price"])
            if same_page in seen or same_offer in seen:  # duplicates count once
                continue
            seen.update((same_page, same_offer))
            offers.append({**offer, "checked_at": checked_at})
    shown = choose_shown(offers, target)
    offers = shown + [o for o in offers if o not in shown]
    return {"query": query, "checked_at": checked_at, "target": str(target),
            "offers": offers, "shown": len(shown), "dropped": dropped}


def _reminders(ctx: ToolContext) -> dict:
    try:
        plan = savings_plan(ctx.inputs["compare_futures"]["futures"])
    except PlanError as exc:
        raise ToolError(str(exc)) from None
    now = ctx.now()
    first = first_month(now)
    plan = {**plan, "first": first.isoformat()}
    ics = build_ics(ctx.goal_id, ctx.goal.get("item") or "goal", plan, first, now)
    waiting = ctx.inputs["compare_futures"].get("waiting")
    if waiting and waiting["first"] != plan["first"]:
        waiting = None  # worked out for another start month: don't show it
    return {"filename": FILENAME, "mime": "text/calendar", "ics": ics, "plan": plan,
            "waiting": waiting}


def run_check(name: str, output: dict, ctx: ToolContext) -> list[CheckResult]:
    from resolute.finance import Futures

    if name == "analyze_spending":
        summary = SpendingSummary.model_validate(output["summary"])
        return check_analyze_spending(ctx.transactions, ctx.file_row_count, summary)
    if name == "compare_futures":
        futures = Futures.model_validate(output["futures"])
        results = check_compare_futures(FuturesInput.model_validate(output["input"]), futures)
        if "waiting" in output:  # outputs saved before this feature have none
            results += check_cost_of_waiting(futures, output["waiting"])
        return results
    if name == "search_prices":
        return check_search_prices(output)
    if name == "create_reminders":
        return check_create_reminders(output, ctx.inputs["compare_futures"]["futures"])
    return [CheckResult(name="known_tool", passed=False, detail=f"No check for {name}.")]
