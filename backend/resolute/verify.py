"""Code checks that decide "verified" (SRS section 6, G9, CLAUDE.md rule 2).

Each check uses a different method from finance.py, so a wrong formula there is
caught here instead of being repeated:
- analyze_spending: add up debits and credits and count rows straight from the
  transactions, then compare with the summary.
- compare_futures: simulate month by month. Savings reach the goal in month N
  and not in month N-1; the EMI balance ends at 0 within 1 paisa; the interest
  added each month sums to extra_interest.
- cost of waiting: step month by month from the reminders' first month to the
  finish, then on by the delay; add the monthly cut once per month of delay.
- search_prices: every kept offer's name and price text are in its page excerpt,
  the price read back from that text is the price shown, the link is https, and
  the price is 50% to 120% of the user's price with the right budget label.
- create_reminders: read the file back with the icalendar library: one event per
  month of the plan, on consecutive 1sts of the month, each stating the amount.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from icalendar import Calendar
from pydantic import BaseModel

from resolute.amounts import normalise, parse_money
from resolute.finance import WAIT_ASSUMPTION, Futures, FuturesInput, SpendingSummary
from resolute.narrate import format_inr
from resolute.statement import Transaction

PAISA = Decimal("0.01")
ZERO = Decimal("0")
MAX_SIMULATED_MONTHS = 10_000


class CheckResult(BaseModel):
    name: str
    passed: bool
    detail: str


def _check(name: str, ok: bool, detail: str) -> CheckResult:
    return CheckResult(name=name, passed=bool(ok), detail=detail)


def count_data_rows(data: bytes) -> int:
    """Rows after the header that have any non-blank cell."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    return sum(1 for row in rows[1:] if any(cell.strip() for cell in row))


# ---------- analyze_spending ----------

def check_analyze_spending(txs: list[Transaction], file_row_count: int,
                           summary: SpendingSummary) -> list[CheckResult]:
    full = set(summary.full_months)
    debits = credits = ZERO
    for tx in txs:
        if f"{tx.date.year:04d}-{tx.date.month:02d}" in full:
            debits += tx.debit
            credits += tx.credit
    n = Decimal(len(full)) if full else Decimal(1)
    category_sum = sum(summary.category_totals.values(), ZERO)
    return [
        _check("row_count", len(txs) == file_row_count == summary.row_count,
               f"file rows {file_row_count}, read {len(txs)}, summary {summary.row_count}"),
        _check("total_debits", debits == summary.total_debits,
               f"debits added directly {debits}, summary {summary.total_debits}"),
        _check("category_totals", category_sum == debits,
               f"categories add up to {category_sum}, debits added directly {debits}"),
        _check("monthly_figures",
               summary.monthly_income == credits / n and summary.monthly_spend == debits / n
               and summary.monthly_surplus == credits / n - debits / n,
               f"income {credits / n}, spend {debits / n} over {len(full)} full months"),
    ]


# ---------- compare_futures ----------

def _months_ok(remaining: Decimal, monthly: Decimal, months: int | None) -> tuple[bool, str]:
    """Save `monthly` each month: reached in month N and not in month N-1."""
    if remaining <= 0:
        return months == 0, f"nothing left to save; got {months}"
    if monthly <= 0:
        return months is None, f"saving {monthly} a month never reaches it; got {months}"
    if months is None or months < 1:
        return False, f"saving {monthly} a month does reach {remaining}; got {months}"
    if months > MAX_SIMULATED_MONTHS:
        return False, f"{months} months is beyond the simulated range"
    saved = ZERO
    before = ZERO
    for _ in range(months):
        before = saved
        saved += monthly
    ok = before < remaining <= saved
    return ok, f"after {months - 1} months {before}, after {months} months {saved}, need {remaining}"


def _subscriptions_total(inp: FuturesInput) -> Decimal:
    seen: dict[str, Decimal] = {}
    for r in inp.unused_subscriptions:
        seen.setdefault(r.merchant, r.amount)
    total = ZERO
    for amount in seen.values():
        total += amount
    return total


def check_compare_futures(inp: FuturesInput, out: Futures) -> list[CheckResult]:
    remaining = inp.price - inp.already_saved if inp.price > inp.already_saved else ZERO
    total_cut = _subscriptions_total(inp)
    for amount in inp.cuts.values():
        total_cut += amount
    cut_monthly = inp.monthly_surplus + total_cut

    nothing_ok, nothing_detail = _months_ok(remaining, inp.monthly_surplus, out.change_nothing.months)
    cut_ok, cut_detail = _months_ok(remaining, cut_monthly, out.cut_spending.months)

    e = out.emi
    r = inp.annual_rate_percent / Decimal(1200)
    balance, interest_sum = e.principal, ZERO
    for _ in range(inp.tenure_months):
        interest = balance * r
        interest_sum += interest
        balance = balance + interest - e.emi
    fits = inp.monthly_surplus > 0 and e.emi <= inp.monthly_surplus

    return [
        _check("remaining", out.remaining == remaining and e.principal == remaining,
               f"price {inp.price} - saved {inp.already_saved} = {remaining}; got {out.remaining}"),
        _check("change_nothing_monthly", out.change_nothing.monthly == inp.monthly_surplus,
               f"surplus {inp.monthly_surplus}; got {out.change_nothing.monthly}"),
        _check("change_nothing_months", nothing_ok, nothing_detail),
        _check("cut_spending_monthly",
               out.cut_spending.total_cut == total_cut and out.cut_spending.monthly == cut_monthly,
               f"cut {total_cut}, monthly {cut_monthly}; got {out.cut_spending.total_cut}, "
               f"{out.cut_spending.monthly}"),
        _check("cut_spending_months", cut_ok, cut_detail),
        _check("emi_terms", e.annual_rate_percent == inp.annual_rate_percent
               and e.tenure_months == inp.tenure_months,
               f"rate {e.annual_rate_percent}, months {e.tenure_months}"),
        _check("emi_balance", abs(balance) <= PAISA,
               f"balance after {inp.tenure_months} payments of {e.emi}: {balance}"),
        _check("emi_interest", abs(interest_sum - e.extra_interest) <= PAISA,
               f"interest added month by month {interest_sum}; extra_interest {e.extra_interest}"),
        _check("emi_total_paid", abs(e.total_paid - e.emi * inp.tenure_months) <= PAISA,
               f"total paid {e.total_paid}"),
        _check("emi_fits", e.fits_in_surplus == fits, f"fits {fits}; got {e.fits_in_surplus}"),
    ]


# ---------- search_prices ----------

MIN_OFFERS = 2
BAND = (Decimal("0.5"), Decimal("1.2"))
QUERY = re.compile(r"^[a-z][a-z \-]{0,39} under (\d+) price in India$")
RUPEE_AMOUNT = re.compile(r"(?:₹|\brs\b|\binr\b)\.?\s*\d")


def _name_then_price(excerpt: str, name: str, price: str) -> bool:
    """Some place in the excerpt where the price comes after the name with no amount between."""
    for n in (i for i in range(len(excerpt)) if excerpt.startswith(name, i)):
        p = excerpt.find(price, n + len(name))
        if p >= 0 and not RUPEE_AMOUNT.search(excerpt[n + len(name):p]):
            return True
    return False


def _read_price(text: str) -> Decimal | None:
    values = {m.value for m in parse_money(text)}
    return values.pop() if len(values) == 1 else None


def _shown_ok(shown: list[dict], everything: list[dict], target: Decimal) -> tuple[bool, str]:
    """At most 8; within budget (closest first) before over budget (closest first); at most 3
    per page when other pages have results; nothing better left out."""
    prices = [Decimal(o["price"]) for o in shown]
    within = [p for p in prices if p <= target]
    over = [p for p in prices if p > target]
    in_order = (prices == within + over and within == sorted(within, reverse=True)
                and over == sorted(over))
    pages = [o["url"] for o in shown]
    many = len({o["url"] for o in everything}) > 1
    per_page_ok = not many or all(pages.count(u) <= 3 for u in set(pages))
    if len(shown) < min(8, len(everything)):  # a page with room left must not hide a result
        left = [o for o in everything if o not in shown and (not many or pages.count(o["url"]) < 3)]
        per_page_ok = per_page_ok and not left
    return (len(shown) <= 8 and in_order and per_page_ok,
            f"{len(shown)} shown: {[str(p) for p in prices]}; pages {sorted(set(pages))}")


def check_search_prices(output: dict) -> list[CheckResult]:
    offers = output.get("offers") or []
    try:
        target = Decimal(output["target"])
        prices = [Decimal(o["price"]) for o in offers]
    except (KeyError, InvalidOperation, TypeError):
        return [_check("prices_readable", False, "the target or a price is not a number")]
    query = QUERY.match(output.get("query", ""))
    low, high = BAND[0] * target, BAND[1] * target
    names_ok = [normalise(o["name_text"]) in o["excerpt"] for o in offers]
    pairs_ok = [_name_then_price(o["excerpt"], normalise(o["name_text"]), normalise(o["price_text"]))
                for o in offers]
    prices_ok = [normalise(o["price_text"]) in o["excerpt"] and _read_price(o["price_text"]) == p
                 for o, p in zip(offers, prices, strict=True)]
    labels = ["within budget" if p <= target else "over budget" for p in prices]
    shown_ok, shown_detail = _shown_ok(offers[:output.get("shown", 0)], offers, target)
    keys = [(o["url"], " ".join(o["name"].casefold().split())) for o in offers]
    same = [(" ".join(o["name"].casefold().split()), o["price"]) for o in offers]
    return [
        _check("offers_found", len(offers) >= MIN_OFFERS, f"{len(offers)} offers kept; need {MIN_OFFERS}"),
        _check("query_from_code", bool(query) and Decimal(query.group(1)) == int(target),
               f"query {output.get('query')!r}"),
        _check("https_links", all(o["url"].startswith("https://") for o in offers), "every link is https"),
        _check("names_on_page", all(names_ok), f"names found in their page text: {names_ok}"),
        _check("prices_on_page", all(prices_ok), f"prices read back from their page text: {prices_ok}"),
        _check("price_follows_name", all(pairs_ok), f"each price follows its name: {pairs_ok}"),
        _check("price_band", all(low <= p <= high for p in prices),
               f"prices {[str(p) for p in prices]} within {low} to {high}"),
        _check("budget_labels", [o["budget"] for o in offers] == labels, f"expected {labels}"),
        _check("no_duplicates", len(set(keys)) == len(keys) and len(set(same)) == len(same),
               f"{len(offers)} offers, {len(set(keys))} distinct"),
        _check("shown_order", shown_ok, shown_detail),
        _check("source_labels", all(o.get("source") in ("shop", "article") for o in offers),
               "each price says whether it came from a shop page or an article"),
    ]


# ---------- cost of waiting ----------

def _money(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def check_cost_of_waiting(futures: Futures, waiting: dict | None) -> list[CheckResult]:
    cut = futures.cut_spending.total_cut
    months = (futures.cut_spending if cut > 0 else futures.change_nothing).months
    reachable = months is not None and months > 0
    shown = waiting is not None
    results = [_check("shown_only_when_reachable", shown == reachable,
                      f"plan takes {months} months; feature shown: {shown}")]
    if not (shown and reachable):
        return results
    first = date.fromisoformat(waiting["first"])
    options = waiting["options"]
    results += [
        _check("first_month", first.day == 1, f"start month {first}"),
        _check("delay_choices", [o["delay_months"] for o in options] == [1, 3, 6],
               f"delays {[o['delay_months'] for o in options]}"),
    ]
    finish = _months_after(first, months)[-1]
    for o in options:
        d = o["delay_months"]
        later = _months_after(finish, d + 1)[-1]
        avoidable = None
        if cut > 0:
            avoidable = ZERO
            for _ in range(d):
                avoidable += cut
        results += [
            _check("start_now_finish", o["start_now_finish"] == finish.isoformat(),
                   f"{months} months from {first} ends {finish}; got {o['start_now_finish']}"),
            _check("later_finish", o["start_later_finish"] == later.isoformat(),
                   f"{d} months later is {later}; got {o['start_later_finish']}"),
            _check("avoidable_spending", _money(o["avoidable_spending"]) == avoidable
                   and _money(o["monthly_cut"]) == (cut if cut > 0 else None),
                   f"{d} months of {cut} cuts is {avoidable}; got {o['avoidable_spending']}"),
            _check("assumption_shown", o["assumption"] == WAIT_ASSUMPTION,
                   f"assumption {o['assumption']!r}"),
        ]
    return results


# ---------- create_reminders ----------

def _months_after(start: date, count: int) -> list[date]:
    days, year, month = [], start.year, start.month
    for _ in range(count):
        days.append(date(year, month, 1))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return days


def check_create_reminders(output: dict, futures: dict) -> list[CheckResult]:
    plan = output["plan"]
    cut = futures["cut_spending"]
    chosen = cut if Decimal(cut["total_cut"]) > 0 else futures["change_nothing"]
    kind = "cut_spending" if Decimal(cut["total_cut"]) > 0 else "change_nothing"
    plan_ok = (plan["kind"] == kind and Decimal(plan["monthly"]) == Decimal(chosen["monthly"])
               and plan["months"] == chosen["months"])
    results = [_check("plan_matches_futures", plan_ok,
                      f"{kind}: {chosen['monthly']} a month for {chosen['months']} months; "
                      f"file plan {plan['kind']}: {plan['monthly']} for {plan['months']}")]
    try:
        events = Calendar.from_ical(output["ics"]).walk("VEVENT")
    except (ValueError, IndexError, KeyError) as exc:
        return [*results, _check("calendar_parses", False, f"not a calendar file: {exc}")]
    results.append(_check("calendar_parses", True, f"{len(events)} events read back"))
    starts = [e.decoded("DTSTART") for e in events]
    want = _months_after(date.fromisoformat(plan["first"]), chosen["months"] or 0)
    amount = format_inr(Decimal(chosen["monthly"]))
    return [
        *results,
        _check("event_count", len(events) == chosen["months"],
               f"{len(events)} events; the plan has {chosen['months']} months"),
        _check("monthly_dates",
               all(isinstance(d, date) and not isinstance(d, datetime) for d in starts)
               and sorted(starts) == want, f"first {want[:1]}, last {want[-1:]}"),
        _check("amounts_in_reminders", all(amount in str(e.get("SUMMARY")) for e in events),
               f"every reminder says {amount}"),
    ]
