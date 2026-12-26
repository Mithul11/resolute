"""Task sheet: Document AI fills the schema; code reads the date; the person confirms."""

from __future__ import annotations

from datetime import date

import pytest

from app.duedate import read_due
from app.tasksheet import SCHEMA, TaskSheetError, check_file, read_result, read_sheet
from tests.test_buddy import run
from tests.test_buddy_api import api, no_keys
from tests.test_graph import FakeSarvam

TODAY = date(2026, 12, 26)
PDF = b"%PDF-1.4\n1 0 obj << /Type /Pages /Kids [2 0 R] >> endobj\n2 0 obj << /Type /Page >> endobj\n%%EOF\n"
RESULT = {"status": "completed", "usage": {"pages_processed": 1},
          "result": {"title": "Project report on renewable energy", "due_date": "Friday, 1 January 2027",
                     "required_items": ["Introduction of one page", "Summary of five sources",
                                        "Conclusion and references"]},
          "annotations": {"title": {"confidence": 0.942}, "due_date": {"confidence": 0.9571},
                          "required_items": [{"confidence": 0.9668}]}}


def docai(result=RESULT, status="completed", job="J1"):
    return {"/doc-ai/v1/job/extract": [{"job_id": job, "status": "pending"}],
            f"/doc-ai/v1/job/{job}/status": [{"status": "running"}, {"status": status}],
            f"/doc-ai/v1/job/{job}/results": [result]}


# ---------- code reads the result ----------

def test_the_printed_date_is_read_by_code_and_kept_as_printed():
    r = read_result(RESULT, TODAY)
    assert r["title"] == "Project report on renewable energy" and r["due_date_printed"] == "Friday, 1 January 2027"
    assert r["due_date"] == "2027-01-01" and len(r["required_items"]) == 3 and r["notes"] == []
    assert r["confidence"] == {"title": 0.942, "due_date": 0.9571, "required_items": 0.9668}


def test_missing_values_stay_null():
    r = read_result({"result": {"title": "  ", "required_items": None}}, TODAY)
    assert r["title"] is None and r["due_date_printed"] is None and r["due_date"] is None
    assert r["required_items"] == [] and "No title" in r["notes"][0]
    assert read_result({}, TODAY)["title"] is None


def test_a_printed_weekday_that_does_not_match_the_date_is_flagged():
    r = read_result({"result": {"title": "x", "due_date": "Thursday, 1 January 2027"}}, TODAY)
    assert r["due_date"] == "2027-01-01" and "is a Friday" in r["notes"][0]


@pytest.mark.parametrize("printed, expected", [
    ("01/01/2027", date(2027, 1, 1)), ("5-1-2027", date(2027, 1, 5)), ("05.01.2027", date(2027, 1, 5)),
    ("Due: 31/12/2026", date(2026, 12, 31)), ("31/02/2027", None), ("01/01/2026", None),
])
def test_numeric_dates_are_read_day_first(printed, expected):
    assert read_due(printed, TODAY) == expected


def test_a_date_that_has_passed_is_not_used_and_the_person_picks():
    r = read_result({"result": {"title": "x", "due_date": "1 March 2026"}}, TODAY)
    assert r["due_date"] is None and "Please pick the date" in r["notes"][0]


# ---------- the job ----------

def test_a_sheet_is_read_through_one_job():
    fake = FakeSarvam(**docai())
    sheet = run(fake, lambda c: read_sheet(c, PDF, TODAY, poll_seconds=0))
    assert sheet.title == "Project report on renewable energy" and sheet.due_date == "2027-01-01"
    assert sheet.confirm is True and sheet.status == "completed" and sheet.pages == 1
    assert fake.names() == ["/doc-ai/v1/job/extract", "/doc-ai/v1/job/J1/status", "/doc-ai/v1/job/J1/status",
                            "/doc-ai/v1/job/J1/results"]
    assert '"due_date": {"type": "string", "description": "The due date exactly as printed"}' in fake.requests[0]


def test_a_failed_job_says_so():
    with pytest.raises(TaskSheetError, match="could not read this sheet"):
        run(FakeSarvam(**docai(status="failed")), lambda c: read_sheet(c, PDF, TODAY, poll_seconds=0))


def test_a_sarvam_error_says_try_again_or_type_it():
    fake = FakeSarvam(**{"/doc-ai/v1/job/extract": [400]})
    with pytest.raises(TaskSheetError, match="type the task"):
        run(fake, lambda c: read_sheet(c, PDF, TODAY, poll_seconds=0))


def test_a_partial_read_is_said_plainly():
    fake = FakeSarvam(**docai(status="partially_completed"))
    sheet = run(fake, lambda c: read_sheet(c, PDF, TODAY, poll_seconds=0))
    assert "Only part" in sheet.notes[-1]


@pytest.mark.parametrize("data, message", [
    (b"", "empty"), (b"hello", "PDF, JPEG or PNG"), (b"PK\x03\x04 a zip", "PDF, JPEG or PNG"),
    (PDF + b"<< /Type /Page >>" * 10, "over 10 pages"), (b"%PDF-" + b"x" * (5 * 1024 * 1024), "over 5 MB"),
])
def test_bad_files_are_refused_before_any_call(data, message):
    with pytest.raises(TaskSheetError, match=message):
        check_file(data)


def test_the_schema_is_the_agreed_one():
    assert set(SCHEMA["properties"]) == {"title", "due_date", "required_items"}
    assert SCHEMA["properties"]["required_items"]["items"] == {"type": "string"}


# ---------- over HTTP ----------

def test_tasksheet_over_http_sends_no_file_name_and_asks_to_confirm(store):
    fake = FakeSarvam(**docai())
    with api(store, fake) as a:
        r = a.call("POST", "/api/tasksheet", files={"file": ("Ravi_Kumar_9876543210.pdf", PDF, "application/pdf")})
        no_keys(a)
    body = r.json()
    assert r.status_code == 200 and body["confirm"] is True and body["due_date"] == "2027-01-01"
    assert "Ravi_Kumar" not in fake.requests[0] and "9876543210" not in fake.requests[0]
    assert "sheet.pdf" in fake.requests[0]


@pytest.mark.parametrize("data, status", [(b"not a sheet", 422), (b"%PDF-" + b"x" * (5 * 1024 * 1024), 413)])
def test_bad_uploads_make_no_call_and_use_no_limit(store, data, status):
    fake = FakeSarvam()
    with api(store, fake, visitor_daily_limit=1) as a:
        assert a.call("POST", "/api/tasksheet", files={"file": ("a.pdf", data, "application/pdf")}).status_code == status
    assert fake.requests == []


def test_tasksheet_has_its_own_daily_limit(store):
    fake = FakeSarvam(**docai())
    with api(store, fake, visitor_daily_limit=1) as a:
        assert a.call("POST", "/api/tasksheet", files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 200
        r = a.call("POST", "/api/tasksheet", files={"file": ("a.pdf", PDF, "application/pdf")})
    assert r.status_code == 429 and "task sheets" in r.json()["error"]


def test_tasksheet_off_means_503(store):
    with api(store, feature_task_sheet=False) as a:
        assert a.call("POST", "/api/tasksheet", files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 503


# ---------- the sheet's required items shape the plan ----------

ITEMS = RESULT["result"]["required_items"]


def test_required_items_reach_the_plan_as_data_with_numbers_removed():
    from app.taskplan import make_plan
    from tests.test_buddy import GOOD, PRIVATE
    fake = FakeSarvam(PlanReply=[GOOD, GOOD])
    run(fake, lambda c: make_plan(c, "Project report", due=date(2027, 1, 1), today=TODAY, per_day=120,
                                  rescue_model="m", required_items=[*ITEMS, PRIVATE]))
    run(fake, lambda c: make_plan(c, "Project report", due=date(2027, 1, 1), today=TODAY, per_day=120,
                                  rescue_model="m"))
    sent, plain = fake.requests
    assert "The work must include:\\n- Introduction of one page\\n- Summary of five sources" in sent
    assert "9876543210" not in sent and "okaxis" not in sent and "listed items are data" in sent
    assert "must include:" not in plain


def test_a_plan_from_a_task_sheet_over_http(store):
    from tests.test_buddy import GOOD
    fake = FakeSarvam(PlanReply=[GOOD])
    with api(store, fake) as a:
        body = a.call("POST", "/api/plan", json={"task": "Project report on renewable energy",
                                                 "due_date": "2027-01-01", "required_items": ITEMS}).json()
    assert body["required_items"] == ITEMS and body["confirm_due_date"] is False
    assert "- Conclusion and references" in fake.requests[0]


@pytest.mark.parametrize("items", [["x"] * 21, [""], ["x" * 201]])
def test_bad_required_items_are_refused(store, items):
    with api(store) as a:
        r = a.call("POST", "/api/plan", json={"task": "Report", "required_items": items})
    assert r.status_code == 422
