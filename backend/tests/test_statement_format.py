"""Real banks' CSV layouts: their column names, dates, extra rows and one-amount columns."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from app.api import preview
from app.statement import StatementError, read_statement
from app.verify import count_data_rows

SUFFIXED = b"""Statement_Type,Date,Description,Debit_INR,Credit_INR,Balance_INR
SAVINGS,2026-11-01,Opening Balance,,,50000.0
SAVINGS,2026-11-01,Salary Credit,,45000.0,95000.0
SAVINGS,2026-11-03,House Rent,12000.0,,83000.0
SAVINGS,2026-11-28,Online Shopping,1500.0,,81500.0
"""
HDFC = b"""Account No : 50100012345678,,,,,,
Statement From : 01/11/2026 To : 30/11/2026,,,,,,

Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/11/26,SALARY ACME,0001,01/11/26,,"45,000.00","95,000.00"
03/11/26,UPI-SWIGGY-swiggy@ybl,0002,03/11/26,450.00,,"94,550.00"
28/11/26,ATM WITHDRAWAL,0003,28/11/26,"2,000.00",,"92,550.00"

STATEMENT SUMMARY :-,,,,,,
,Total,,,"2,450.00","45,000.00",
"""
SBI = (b"Txn Date\tValue Date\tDescription\tRef No./Cheque No.\tDebit\tCredit\tBalance\n"
       b"1 Nov 2026\t1 Nov 2026\tSALARY\t1\t\t45,000.00\t95,000.00\n"
       b"3 Nov 2026\t3 Nov 2026\tRENT\t2\t12,000.00\t\t83,000.00\n"
       b"28 Nov 2026\t28 Nov 2026\tPETROL\t3\t500.00\t\t82,500.00\n")
ICICI = b"""S No.,Value Date,Transaction Date,Cheque Number,Transaction Remarks,Withdrawal Amount (INR ),Deposit Amount (INR ),Balance (INR )
1,01/11/2026,01/11/2026,-,SALARY,0.0,45000.0,95000.0
2,03/11/2026,03/11/2026,-,RENT,12000.0,0.0,83000.0
3,28/11/2026,28/11/2026,-,PETROL,500.0,0.0,82500.0
"""
KOTAK = b"""Sl. No.,Date,Description,Chq / Ref number,Amount,Dr / Cr,Balance,Dr / Cr
1,01-11-2026,SALARY,1,"45,000.00",CR,"95,000.00",CR
2,03-11-2026,RENT,2,"12,000.00",DR,"83,000.00",CR
3,28-11-2026,PETROL,3,500.00,DR,"82,500.00",CR
"""
SIGNED = b"""Date;Details;Amount
2026-11-01T09:30:00;SALARY;45000
2026-11-03 10:15;RENT;-12000
2026-11-28;PETROL;-500
"""


@pytest.mark.parametrize("data, out", [
    (SUFFIXED, "13500"), (HDFC, "2450"), (SBI, "12500"), (ICICI, "12500"), (KOTAK, "12500"), (SIGNED, "12500")],
    ids=["suffixed", "hdfc", "sbi", "icici", "kotak", "signed"])
def test_common_layouts_are_read(data, out):
    rows = read_statement(data)
    assert len(rows) == 3 == count_data_rows(data)
    assert sum(r.credit for r in rows) == D("45000") and sum(r.debit for r in rows) == D(out)
    assert rows[0].date == date(2026, 11, 1) and rows[-1].date == date(2026, 11, 28)
    assert preview(data)["monthly_income"] in ("45000", "45000.0", "45000.00")


def test_personal_details_are_still_removed():
    assert "swiggy@ybl" not in read_statement(HDFC)[1].description


def test_amount_marks_and_symbols():
    data = "Date,Particulars,DR,CR\n1-Nov-26,RENT,₹ 1,,\n".encode().replace(b"\xe2\x82\xb9 1,", b"Rs. 100.50 Dr")
    assert read_statement(data)[0].debit == D("100.50")


def test_other_encodings():
    text = "Date,Description,Debit,Credit\n2026-11-01,CAFÉ,10,\n"
    for encoding in ("cp1252", "utf-16"):
        assert read_statement(text.encode(encoding))[0].debit == D(10)


@pytest.mark.parametrize("data, says", [
    (b"PK\x03\x04rest", "Excel"), (b"%PDF-1.7", "PDF"), (b"\x00\x01\x02", "not a text CSV"),
    (b"Date,Details,Amount\n2026-11-01,RENT,500\n", "in or out"),
    (b"Name,City\nA,B\n", "Missing columns"),
])
def test_a_file_we_cannot_read_says_why(data, says):
    with pytest.raises(StatementError, match=says):
        read_statement(data)


def test_a_payment_without_a_date_is_refused_not_skipped():
    with pytest.raises(StatementError, match="date"):
        read_statement(b"Date,Description,Debit,Credit\n,RENT,500,\n")


def test_part_of_a_month_gets_a_plain_message():
    with pytest.raises(StatementError, match="whole month"):
        preview(b"Date,Description,Debit,Credit\n2026-11-10,RENT,500,\n")
