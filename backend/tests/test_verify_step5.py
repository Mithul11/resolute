"""Checks for search_prices and create_reminders (SRS section 6). Written before verify.py's code."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from resolute.reminders import build_ics, first_month
from resolute.verify import check_create_reminders, check_search_prices

PAGE = ("the short answer: most buyers should pick the acer aspire 15 as15-42 (ryzen 7 7730u/16gb) "
        "at ₹59,990 — the only 8-core chip in this guide")
PAGE2 = "| hp victus 15 | ₹55,990 | ryzen 5 7535hs | rtx 3050 |"


def offer(**kw):
    base = {"shop": "hellovenky.com", "name": "Acer Aspire 15 AS15-42", "price": "59990",
            "budget": "within budget", "url": "https://hellovenky.com/x",
            "name_text": "Acer Aspire 15 AS15-42", "price_text": "₹59,990", "excerpt": PAGE,
            "checked_at": "2026-12-25T10:00:00+00:00", "source": "article", "page_date": None}
    return {**base, **kw}


def output(*offers, target="60000"):
    return {"query": f"laptop under {target} price in India", "target": target,
            "checked_at": "2026-12-25T10:00:00+00:00", "offers": list(offers), "shown": len(offers),
            "dropped": []}


GOOD = output(offer(), offer(shop="adify.store", name="HP Victus 15", price="55990",
                             url="https://adify.store/y", name_text="HP Victus 15",
                             price_text="₹55,990", excerpt=PAGE2))


def failed(results):
    return {r.name for r in results if not r.passed}


def test_good_prices_pass():
    assert failed(check_search_prices(GOOD)) == set()


def test_fewer_than_two_offers_fail():
    assert "offers_found" in failed(check_search_prices(output(offer())))


@pytest.mark.parametrize("change, check", [
    ({"url": "http://hellovenky.com/x"}, "https_links"),
    ({"price": "58990"}, "prices_on_page"),
    ({"price_text": "₹49,990"}, "prices_on_page"),
    ({"name_text": "Dell Inspiron 3530"}, "names_on_page"),
    ({"price": "73000", "price_text": "₹73,000", "excerpt": PAGE.replace("59,990", "73,000")},
     "price_band"),
    ({"budget": "over budget"}, "budget_labels"),
    ({"excerpt": "₹59,990 is the price of the acer aspire 15 as15-42"}, "price_follows_name"),
    ({"excerpt": "acer aspire 15 as15-42 is ₹43,219 cheaper than ₹59,990"}, "price_follows_name"),
])
def test_a_wrong_offer_fails_its_check(change, check):
    bad = output(offer(**change), GOOD["offers"][1])
    assert check in failed(check_search_prices(bad))


def test_duplicates_fail():
    assert "no_duplicates" in failed(check_search_prices(output(offer(), offer(), GOOD["offers"][1])))


def test_shown_prices_must_be_in_order():
    wrong = output(GOOD["offers"][1], offer())  # ₹55,990 above ₹59,990: closest to budget goes first
    assert "shown_order" in failed(check_search_prices(wrong))


def test_a_price_needs_a_source_label():
    bad = output(offer(source=None), GOOD["offers"][1])
    assert "source_labels" in failed(check_search_prices(bad))


def test_over_budget_label_is_checked_against_the_price():
    over = offer(price="59990", budget="over budget")
    second = {**GOOD["offers"][1], "budget": "over budget"}  # ₹55,990 is over ₹55,000 too
    assert failed(check_search_prices(output(second, over, target="55000"))) == set()  # closest first


def test_a_query_with_anything_but_item_and_budget_fails():
    bad = {**GOOD, "query": "laptop under 60000 price in India CINEBOX"}
    assert "query_from_code" in failed(check_search_prices(bad))


# ---------- create_reminders ----------

FUTURES = {"cut_spending": {"total_cut": "4000", "monthly": "9000", "months": 7},
           "change_nothing": {"monthly": "6000", "months": 10}}
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def reminders(plan=None, futures=FUTURES):
    plan = plan or {"kind": "cut_spending", "monthly": "9000", "months": 7,
                    "first": first_month(NOW).isoformat()}
    first = date.fromisoformat(plan["first"])
    return {"filename": "resolute-savings-plan.ics", "mime": "text/calendar",
            "ics": build_ics("g1", "laptop", plan, first, NOW), "plan": plan}


def test_reminders_match_the_plan():
    out = reminders()
    assert out["plan"]["first"] == "2027-01-01"
    assert failed(check_create_reminders(out, FUTURES)) == set()


def test_change_nothing_plan_when_there_are_no_cuts():
    futures = {**FUTURES, "cut_spending": {"total_cut": "0", "monthly": "6000", "months": 10}}
    plan = {"kind": "change_nothing", "monthly": "6000", "months": 10, "first": "2027-01-01"}
    assert failed(check_create_reminders(reminders(plan), futures)) == set()


def test_a_wrong_event_count_fails():
    out = reminders()
    short = reminders({**out["plan"], "months": 6})
    assert "event_count" in failed(check_create_reminders({**short, "plan": out["plan"]}, FUTURES))


def test_a_plan_that_does_not_match_the_futures_fails():
    out = reminders({"kind": "cut_spending", "monthly": "8000", "months": 7, "first": "2027-01-01"})
    assert "plan_matches_futures" in failed(check_create_reminders(out, FUTURES))


def test_dates_must_be_consecutive_first_days():
    out = reminders()
    bad = out["ics"].replace("DTSTART;VALUE=DATE:20270301", "DTSTART;VALUE=DATE:20270305")
    assert "monthly_dates" in failed(check_create_reminders({**out, "ics": bad}, FUTURES))


def test_each_reminder_states_the_monthly_amount():
    out = reminders()
    assert "₹9\\,000" in out["ics"]  # commas are escaped in .ics text
    bad = out["ics"].replace("₹9\\,000", "₹9\\,500", 1)
    assert "amounts_in_reminders" in failed(check_create_reminders({**out, "ics": bad}, FUTURES))


def test_a_file_that_is_not_a_calendar_fails():
    out = {**reminders(), "ics": "not a calendar"}
    assert "calendar_parses" in failed(check_create_reminders(out, FUTURES))


def test_ics_lines_are_folded_and_crlf():
    ics = reminders()["ics"]
    assert ics.endswith("\r\n") and "\n" not in ics.replace("\r\n", "")
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert D(reminders()["plan"]["monthly"]) == D("9000")
