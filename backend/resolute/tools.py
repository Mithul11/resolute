"""The tools a plan may use (SRS section 6). Step 3 has only analyze_spending and
compare_futures. Tools get data from code, never from the LLM: the statement from
the upload, amounts from the user's words, cuts and unused subscriptions from
the user's own choices."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from resolute.amounts import GoalFacts
from resolute.finance import (
    FLEXIBLE,
    CutError,
    FuturesInput,
    SpendingSummary,
    analyze_spending,
    compare_futures,
)
from resolute.statement import Transaction
from resolute.verify import CheckResult, check_analyze_spending, check_compare_futures


class ToolError(Exception):
    """The tool could not run. The message is safe to show. Not retried."""


class TransientToolError(ToolError):
    """Timeout, 429 or 503: retried at most twice, after 2 s then 4 s (SRS section 8)."""


class FatalToolError(ToolError):
    """Bad key (401, 403) or finished credits (402): the run stops; retrying can't help."""


def error_for_status(status: int, service: str) -> ToolError:
    """The error a tool should raise for an HTTP status from `service`."""
    if status in (429, 503):
        return TransientToolError(f"{service} is busy (HTTP {status}).")
    if status == 402:
        return FatalToolError(f"{service} credits are finished (HTTP 402).")
    if status in (401, 403):
        return FatalToolError(f"{service} rejected the API key (HTTP {status}).")
    return ToolError(f"{service} returned HTTP {status}.")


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


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    needs: tuple[str, ...] = ()  # tools whose output this one reads
    needs_statement: bool = False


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


def run_tool(name: str, *, transactions: list[Transaction], facts: GoalFacts,
             choices: Choices, inputs: dict[str, dict]) -> dict:
    """Run one tool. `inputs` maps a needed tool's name to its verified output."""
    if name == "analyze_spending":
        return {"summary": analyze_spending(transactions).model_dump(mode="json")}
    if name == "compare_futures":
        summary = SpendingSummary.model_validate(inputs["analyze_spending"]["summary"])
        fin = _futures_input(summary, facts, choices)
        try:
            futures = compare_futures(fin)
        except (CutError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return {"input": fin.model_dump(mode="json"), "futures": futures.model_dump(mode="json")}
    raise ToolError(f"Unknown tool {name}.")


def run_check(name: str, output: dict, *, transactions: list[Transaction],
              file_row_count: int) -> list[CheckResult]:
    from resolute.finance import Futures

    if name == "analyze_spending":
        summary = SpendingSummary.model_validate(output["summary"])
        return check_analyze_spending(transactions, file_row_count, summary)
    if name == "compare_futures":
        return check_compare_futures(FuturesInput.model_validate(output["input"]),
                                     Futures.model_validate(output["futures"]))
    return [CheckResult(name="known_tool", passed=False, detail=f"No check for {name}.")]
