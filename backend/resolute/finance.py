"""Money maths (SRS F3-F7, F10, section 5). Pure functions, Decimal throughout.

Nothing here rounds. Call to_display() only when showing a number.
"""

from __future__ import annotations

from collections import defaultdict
from calendar import monthrange
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field

from resolute.categories import match_rule
from resolute.statement import Transaction

ZERO = Decimal("0")
MAX_CUT_SHARE = Decimal("0.70")
FLEXIBLE = ("Food delivery", "Shopping", "Entertainment")  # subscriptions: via the unused list
EDGE_DAYS = 7  # an edge month needs activity in its first and last 7 days to count as full

NOTES = (
    "This compares your options. It is not financial advice.",
    "The EMI excludes processing fees and GST.",
    "The interest rate is an assumption you can change, not a quote.",
)


class FinanceError(ValueError):
    """The statement can't support an analysis. The message is safe to show."""


class CutError(ValueError):
    """A requested cut breaks the rules in SRS F6 / section 5."""


class Recurring(BaseModel):
    merchant: str
    category: str
    amount: Decimal  # most recent amount
    count: int
    first_date: str
    last_date: str


class SpendingSummary(BaseModel):
    row_count: int
    full_months: list[str]
    excluded_months: list[str]
    months_count: int
    total_credits: Decimal  # full months only
    total_debits: Decimal  # full months only
    category_totals: dict[str, Decimal]  # full months only
    monthly_income: Decimal
    monthly_spend: Decimal
    monthly_surplus: Decimal
    monthly_by_category: dict[str, Decimal]
    top_categories: list[tuple[str, Decimal]]
    recurring: list[Recurring]
    recurring_subscriptions: list[Recurring]
    warnings: list[str] = Field(default_factory=list)


def to_display(amount: Decimal) -> Decimal:
    """Round to paise for display only."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def categorise(description: str) -> str:
    rule = match_rule(description)
    return rule[0] if rule else "Other"


def merchant_of(description: str) -> str:
    rule = match_rule(description)
    if rule:
        return rule[1]
    words = [w for w in description.upper().replace("/", " ").split()
             if not w.startswith("[") and not any(c.isdigit() for c in w)]
    return " ".join(words) or description.upper()


def _payee_redacted(description: str) -> bool:
    """True when the payee is hidden: a [NAME], or placeholders with no known merchant.
    Such payments may go to different people, so they are never grouped as recurring."""
    if "[NAME]" in description:
        return True
    return "[" in description and match_rule(description) is None


def _month_key(tx: Transaction) -> str:
    return f"{tx.date.year:04d}-{tx.date.month:02d}"


def _full_months(transactions: list[Transaction]) -> tuple[list[str], list[str]]:
    by_month: dict[str, list[int]] = defaultdict(list)
    for tx in transactions:
        by_month[_month_key(tx)].append(tx.date.day)
    months = sorted(by_month)
    full, excluded = [], []
    for i, key in enumerate(months):
        if 0 < i < len(months) - 1:
            full.append(key)  # the statement runs right through this month
            continue
        year, month = map(int, key.split("-"))
        last_day = monthrange(year, month)[1]
        days = by_month[key]
        starts = min(days) <= EDGE_DAYS
        ends = max(days) > last_day - EDGE_DAYS
        (full if starts and ends else excluded).append(key)
    return full, excluded


def _within_5_percent(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= Decimal("0.05") * max(a, b)


def find_recurring(transactions: list[Transaction]) -> list[Recurring]:
    """Same merchant, amounts within 5%, 25 to 35 days apart, at least 3 times.
    Payments whose payee was redacted are skipped."""
    by_merchant: dict[str, list[Transaction]] = defaultdict(list)
    for tx in transactions:
        if tx.debit > 0 and not _payee_redacted(tx.description):
            by_merchant[merchant_of(tx.description)].append(tx)
    found: list[Recurring] = []
    for merchant, txs in by_merchant.items():
        txs = sorted(txs, key=lambda t: t.date)
        for start, first in enumerate(txs):
            chain = [first]
            for tx in txs[start + 1:]:
                gap = (tx.date - chain[-1].date).days
                if 25 <= gap <= 35 and _within_5_percent(tx.debit, first.debit):
                    chain.append(tx)
            if len(chain) >= 3:
                found.append(Recurring(
                    merchant=merchant, category=categorise(first.description),
                    amount=chain[-1].debit, count=len(chain),
                    first_date=chain[0].date.isoformat(), last_date=chain[-1].date.isoformat(),
                ))
                break
    return sorted(found, key=lambda r: (r.first_date, r.merchant))


def analyze_spending(transactions: list[Transaction]) -> SpendingSummary:
    if not transactions:
        raise FinanceError("The statement has no transactions.")
    full, excluded = _full_months(transactions)
    if not full:
        raise FinanceError("The statement needs at least one full month to work out monthly totals.")
    in_full = [tx for tx in transactions if _month_key(tx) in set(full)]
    n = Decimal(len(full))

    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for tx in in_full:
        if tx.debit > 0:
            totals[categorise(tx.description)] += tx.debit
    total_debits = sum((tx.debit for tx in in_full), ZERO)
    total_credits = sum((tx.credit for tx in in_full), ZERO)
    monthly = {cat: amount / n for cat, amount in totals.items()}
    income, spend = total_credits / n, total_debits / n
    surplus = income - spend

    warnings = []
    if surplus < 0:
        warnings.append("You spend more than you earn each month, so there is no surplus to save from.")
    elif surplus == 0:
        warnings.append("You spend everything you earn each month, so there is no surplus to save from.")

    recurring = find_recurring(transactions)
    return SpendingSummary(
        row_count=len(transactions), full_months=full, excluded_months=excluded,
        months_count=len(full), total_credits=total_credits, total_debits=total_debits,
        category_totals=dict(totals), monthly_income=income, monthly_spend=spend,
        monthly_surplus=surplus, monthly_by_category=monthly,
        top_categories=sorted(monthly.items(), key=lambda kv: kv[1], reverse=True),
        recurring=recurring,
        recurring_subscriptions=[r for r in recurring if r.category == "Subscriptions"],
        warnings=warnings,
    )


# ---------- futures (F7, section 5) ----------

def months_to_goal(remaining: Decimal, monthly_saving: Decimal) -> int | None:
    """ceil(remaining / monthly saving); None means not reachable."""
    if remaining <= 0:
        return 0
    if monthly_saving <= 0:
        return None
    return int((remaining / monthly_saving).to_integral_value(rounding=ROUND_CEILING))


def emi(principal: Decimal, annual_rate_percent: Decimal, months: int) -> Decimal:
    """P*r*(1+r)^n / ((1+r)^n - 1), r = yearly rate / 12 / 100; P/n when r = 0. Unrounded."""
    if months < 1:
        raise ValueError("Tenure must be at least 1 month.")
    if annual_rate_percent < 0:
        raise ValueError("Interest rate can't be negative.")
    r = annual_rate_percent / Decimal(12) / Decimal(100)
    if r == 0:
        return principal / Decimal(months)
    growth = (1 + r) ** months
    return principal * r * growth / (growth - 1)


def cut_limits(monthly_by_category: dict[str, Decimal], unused_subscriptions: list[Recurring]) -> dict[str, Decimal]:
    """Largest allowed cut per category: 70% of a flexible one; all of the unused subscriptions."""
    limits = {cat: monthly_by_category[cat] * MAX_CUT_SHARE for cat in FLEXIBLE if cat in monthly_by_category}
    limits["Subscriptions"] = _subscriptions_cut(unused_subscriptions)
    return limits


def _subscriptions_cut(unused: list[Recurring]) -> Decimal:
    by_merchant = {r.merchant: r.amount for r in unused}
    return sum(by_merchant.values(), ZERO)


class FuturesInput(BaseModel):
    monthly_surplus: Decimal
    monthly_by_category: dict[str, Decimal]
    price: Decimal
    already_saved: Decimal = ZERO
    cuts: dict[str, Decimal] = Field(default_factory=dict)
    unused_subscriptions: list[Recurring] = Field(default_factory=list)
    annual_rate_percent: Decimal = Decimal("16")
    tenure_months: int = 12


class SavingFuture(BaseModel):
    monthly: Decimal
    months: int | None  # None: not reachable


class CutFuture(SavingFuture):
    cuts: dict[str, Decimal]
    subscriptions_cut: Decimal
    total_cut: Decimal


class EmiFuture(BaseModel):
    annual_rate_percent: Decimal
    tenure_months: int
    principal: Decimal
    emi: Decimal
    total_paid: Decimal
    extra_interest: Decimal
    fits_in_surplus: bool


class Futures(BaseModel):
    remaining: Decimal
    change_nothing: SavingFuture
    cut_spending: CutFuture
    emi: EmiFuture
    warnings: list[str]
    notes: list[str]


def _check_cuts(cuts: dict[str, Decimal], monthly_by_category: dict[str, Decimal]) -> None:
    for category, amount in cuts.items():
        if category == "Subscriptions":
            raise CutError("Subscriptions are cut only by marking them unused.")
        if category not in FLEXIBLE:
            raise CutError(f"{category} is not a flexible category, so it can't be cut.")
        if amount < 0:
            raise CutError(f"The cut for {category} can't be negative.")
        limit = monthly_by_category.get(category, ZERO) * MAX_CUT_SHARE
        if amount > limit:
            raise CutError(f"A cut can be at most 70% of {category} ({to_display(limit)} a month).")


def compare_futures(inp: FuturesInput) -> Futures:
    """Change nothing, cut spending, or buy now on EMI."""
    _check_cuts(inp.cuts, inp.monthly_by_category)
    remaining = max(inp.price - inp.already_saved, ZERO)
    surplus = inp.monthly_surplus

    subs_cut = _subscriptions_cut(inp.unused_subscriptions)
    total_cut = sum(inp.cuts.values(), ZERO) + subs_cut
    cut_monthly = surplus + total_cut

    payment = emi(remaining, inp.annual_rate_percent, inp.tenure_months)
    total_paid = payment * inp.tenure_months
    fits = surplus > 0 and payment <= surplus

    warnings = []
    if remaining > 0 and surplus <= 0:
        warnings.append("With no monthly surplus, the goal is not reachable without changes.")
    if remaining > 0 and cut_monthly <= 0:
        warnings.append("Even with these cuts, the goal is not reachable.")
    if remaining > 0 and not fits:
        warnings.append("The EMI is more than your monthly surplus.")

    return Futures(
        remaining=remaining,
        change_nothing=SavingFuture(monthly=surplus, months=months_to_goal(remaining, surplus)),
        cut_spending=CutFuture(
            monthly=cut_monthly, months=months_to_goal(remaining, cut_monthly),
            cuts=dict(inp.cuts), subscriptions_cut=subs_cut, total_cut=total_cut,
        ),
        emi=EmiFuture(
            annual_rate_percent=inp.annual_rate_percent, tenure_months=inp.tenure_months,
            principal=remaining, emi=payment, total_paid=total_paid,
            extra_interest=total_paid - remaining, fits_in_surplus=fits,
        ),
        warnings=warnings,
        notes=list(NOTES),
    )


# ---------- Cost of waiting: the same plan started 1, 3 or 6 months later ----------

DELAYS = (1, 3, 6)
WAIT_ASSUMPTION = "Assumes nothing is saved while you wait."


class WaitError(ValueError):
    """A delay or start month the feature does not offer."""


class Waiting(BaseModel):
    delay_months: int
    start_now_finish: date  # 1st of the month of the last saving, starting now
    start_later_finish: date
    monthly_cut: Decimal | None  # None: the user chose no cuts
    avoidable_spending: Decimal | None
    assumption: str


def _month_plus(start: date, k: int) -> date:
    month = start.month - 1 + k
    return date(start.year + month // 12, month % 12 + 1, 1)


def cost_of_waiting(futures: Futures, delay: int, first: date) -> Waiting | None:
    """The reminders' plan (cut spending if cuts were chosen, else change nothing), started
    `delay` months after `first`. None when that plan never reaches the goal, or nothing
    is left to save."""
    if delay not in DELAYS:
        raise WaitError(f"The delay must be 1, 3 or 6 months, not {delay}.")
    if first.day != 1:
        raise WaitError("The start month must be given as its 1st day.")
    cut = futures.cut_spending.total_cut
    plan = futures.cut_spending if cut > 0 else futures.change_nothing
    if plan.months is None or plan.months < 1:
        return None
    finish = _month_plus(first, plan.months - 1)
    return Waiting(
        delay_months=delay, start_now_finish=finish,
        start_later_finish=_month_plus(finish, delay),
        monthly_cut=cut if cut > 0 else None,
        avoidable_spending=cut * delay if cut > 0 else None,
        assumption=WAIT_ASSUMPTION,
    )


def waiting_options(futures: Futures, first: date) -> dict | None:
    """All three delays, ready to store and show. None: don't show the feature."""
    options = [cost_of_waiting(futures, d, first) for d in DELAYS]
    if options[0] is None:
        return None
    return {"first": first.isoformat(), "options": [o.model_dump(mode="json") for o in options]}
