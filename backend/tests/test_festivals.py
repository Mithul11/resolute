"""Festival alert and spending nudge: code only, dates from official lists, never a guess."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from app.festivals import catalogue, festival_alerts, festival_keys, table
from app.nudge import nudges
from app.statement import read_statement
from tests.test_buddy_api import api, no_keys
from tests.test_graph import FakeSarvam

HEADER = "date,description,debit,credit,balance\n"


def month(m: str, food="2000", transport="1000", bills="1000", extra="") -> str:
    return (f"{m}-01,SALARY CREDIT ACME LABS,,50000,\n{m}-02,NEFT RENT PAYMENT,8000,,\n"
            f"{m}-10,UPI/QUICKBITE/FOOD ORDER,{food},,\n{m}-12,UPI/CITYCAB/RIDE,{transport},,\n"
            f"{m}-15,ELECTRICITY BILL,{bills},,\n{extra}{m}-28,UPI/FRESHMART/GROCERY,0.01,,\n")


# Aug to Oct: 12,000.01 spent each month. Nov (Diwali, 8 Nov 2026): 7,590 more, with 6,200 of shopping;
# food 40% up, transport exactly 30% up, bills 29% up.
CSV = (HEADER + month("2026-08") + month("2026-09") + month("2026-10")
       + month("2026-11", food="2800", transport="1300", bills="1290",
               extra="2026-11-05,POS SHOPKART,6200,,\n")).encode()
TXS = read_statement(CSV)
BEFORE_DIWALI_2027 = date(2027, 10, 5)  # Diwali 2027 is 29 Oct, 24 days away


# ---------- the dated table ----------

def test_every_date_has_an_official_source_and_the_dates_are_as_listed():
    t = table()
    assert set(t["festivals"]) == {"new_year", "sankranti_pongal", "holi", "eid_ul_fitr", "onam", "durga_puja",
                                   "diwali", "christmas"}
    for fest in t["festivals"].values():
        for d in fest["dates"]:
            assert d["source"] in t["sources"] and t["sources"][d["source"]]["url"].startswith("https://")
            assert d["list"] in ("gazetted", "restricted") and d["listed_as"]
    got = {k: [d["date"] for d in f["dates"]] for k, f in t["festivals"].items()}
    assert got["diwali"] == ["2026-11-08", "2027-10-29"] and got["holi"] == ["2026-03-04", "2027-03-23"]
    assert got["eid_ul_fitr"] == ["2026-03-21", "2027-03-10"] and got["onam"] == ["2026-08-26", "2027-09-12"]
    assert got["durga_puja"] == ["2026-10-19", "2027-10-07"] and got["sankranti_pongal"][1] == "2027-01-14"
    assert "moon" in t["festivals"]["eid_ul_fitr"]["moon_note"]


def test_the_catalogue_gives_each_next_date_with_its_source():
    by_key = {f["key"]: f for f in catalogue(date(2026, 12, 26))}
    assert by_key["new_year"]["next_date"] == "2027-01-01" and by_key["christmas"]["next_date"] == "2027-12-25"
    assert "16 July 2026" in by_key["diwali"]["source"]["title"]


# ---------- festival alert ----------

def test_no_festival_is_assumed():
    assert festival_alerts(TXS, [], BEFORE_DIWALI_2027, Decimal("30000")) == []


def test_only_festivals_within_30_days_alert():
    keys = [a["key"] for a in festival_alerts(TXS, festival_keys(), BEFORE_DIWALI_2027)]
    assert keys == ["durga_puja", "diwali"]  # 7 Oct and 29 Oct; Christmas is 81 days away


def test_last_diwali_is_compared_with_a_usual_month_and_an_amount_is_suggested():
    [a] = festival_alerts(TXS, ["diwali"], BEFORE_DIWALI_2027, Decimal("30000"))
    assert a["days_away"] == 24 and a["usual_months"] == ["2026-08", "2026-09", "2026-10"]
    assert a["last_time"] == {"date": "2026-11-08", "month": "2026-11", "month_spend": "19590.01",
                              "extra": "7590.00"}
    assert a["usual_month_spend"] == "12000.01" and a["room"] == "7999.99" and not a["needs_budget"]
    assert "₹7,590 more than a usual month" in a["message"] and "up to ₹8,000 more" in a["message"]


def test_a_goal_that_uses_all_the_surplus_gets_no_amount_and_no_scolding():
    [a] = festival_alerts(TXS, ["diwali"], BEFORE_DIWALI_2027, Decimal("40000"))
    assert a["room"] == "0.00" and "One option" in a["message"]
    assert not any(w in a["message"].lower() for w in ("lazy", "should", "careless", "overspent"))


def test_without_the_goals_saving_it_asks_for_it_rather_than_guessing():
    [a] = festival_alerts(TXS, ["diwali"], BEFORE_DIWALI_2027)
    assert a["room"] is None and "monthly saving" in a["message"]


def test_no_earlier_festival_in_the_statement_asks_for_a_budget():
    [a] = festival_alerts(TXS, ["new_year"], date(2026, 12, 26), Decimal("30000"))
    assert a["needs_budget"] and a["last_time"] is None and "won't guess" in a["message"]
    [b] = festival_alerts(TXS, ["new_year"], date(2026, 12, 26), Decimal("30000"),
                          {"new_year": Decimal("9000")})
    assert b["budget"] == "9000.00" and b["budget_fits"] is False


def test_a_month_with_another_chosen_festival_is_not_a_usual_month():
    [a] = festival_alerts(TXS, ["diwali", "durga_puja"], BEFORE_DIWALI_2027)[1:]
    assert a["usual_months"] == ["2026-08", "2026-09"]


# ---------- nudge ----------

def test_a_category_30_percent_or_more_above_usual_is_nudged_with_a_fact_and_one_option():
    n = nudges(TXS, ["diwali"])
    assert n["month"] == "2026-11" and n["usual_months"] == ["2026-08", "2026-09", "2026-10"]
    assert [(i["category"], i["percent_above"]) for i in n["items"]] == [("Food delivery", 40), ("Transport", 30)]
    food = n["items"][0]
    assert food["fact"] == "You spent ₹2,800 on Food delivery in November 2026, 40% more than your usual ₹2,000."
    assert food["option"] == "One option: set a ₹2,000 limit for Food delivery next month."
    assert n["festival_note"] == "November 2026 had Diwali, which may explain some of this."


def test_new_spending_with_no_usual_month_is_not_nudged():
    assert "Shopping" not in [i["category"] for i in nudges(TXS)["items"]]


def test_one_full_month_is_not_enough_for_a_nudge():
    n = nudges(read_statement((HEADER + month("2026-08")).encode()))
    assert n["items"] == [] and "two full months" in n["note"]


# ---------- over HTTP ----------

def test_festivals_over_http_make_no_model_call(store):
    fake = FakeSarvam()
    with api(store, fake) as a:
        listed = a.call("GET", "/api/festivals").json()
        alerts = a.call("POST", "/api/festivals/alerts", files={"file": ("s.csv", CSV, "text/csv")},
                        data={"festivals": "new_year,christmas", "monthly_saving": "30000",
                              "budgets": json.dumps({"new_year": 2000})}).json()
        nudge = a.call("POST", "/api/nudge", data={"use_sample": "true"}).json()
        no_keys(a)
    assert fake.requests == [] and len(listed["festivals"]) == 8 and "don't assume" in listed["choose"]
    # the tests' clock is 25 Dec 2026: Christmas today, New Year in 7 days; neither is in the statement
    assert [x["key"] for x in alerts["alerts"]] == ["new_year", "christmas"]
    assert alerts["alerts"][0]["budget_fits"] is True and alerts["alerts"][1]["needs_budget"]
    assert nudge["threshold_percent"] == 30 and nudge["month"] == "2026-11"


@pytest.mark.parametrize("data, message", [
    ({"use_sample": "true"}, "Choose which festivals"),
    ({"use_sample": "true", "festivals": "diwali,easter"}, "Unknown festival: easter"),
    ({"use_sample": "true", "festivals": "diwali", "monthly_saving": "-1"}, "between ₹0"),
    ({"use_sample": "true", "festivals": "diwali", "budgets": "[1]"}, "Budgets must look like"),
    ({"festivals": "diwali"}, "Attach a CSV"),
])
def test_bad_alert_requests_get_a_reason(store, data, message):
    with api(store) as a:
        r = a.call("POST", "/api/festivals/alerts", data=data)
    assert r.status_code == 400 and message in r.json()["error"]


def test_festival_and_nudge_can_be_turned_off(store):
    with api(store, feature_festival=False, feature_nudge=False) as a:
        assert a.call("GET", "/api/festivals").status_code == 503
        assert a.call("POST", "/api/nudge", data={"use_sample": "true"}).status_code == 503
