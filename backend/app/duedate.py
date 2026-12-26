"""Read a due date from the user's words. Code reads it; the user confirms it.

Understood: an ISO date; today / tomorrow / day after tomorrow; a weekday ("Friday",
"next Friday"); "in 3 days" / "in 2 weeks"; "1 January 2027", "Jan 1", "1st Jan";
a numeric date, day first as printed in India ("01/01/2027", "1-1-2027", "01.01.2027");
and the Hindi and Tamil words for today, tomorrow, the day after and the weekdays.
Anything else, or a date in the past, gives None and the user picks the date.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = {
    0: ("monday", "mon", "सोमवार", "திங்கள்"), 1: ("tuesday", "tue", "tues", "मंगलवार", "செவ்வாய்"),
    2: ("wednesday", "wed", "बुधवार", "புதன்"), 3: ("thursday", "thu", "thurs", "गुरुवार", "வியாழன்"),
    4: ("friday", "fri", "शुक्रवार", "வெள்ளி"), 5: ("saturday", "sat", "शनिवार", "சனி"),
    6: ("sunday", "sun", "रविवार", "ஞாயிறு"),
}
MONTHS = {name: i + 1 for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",),
    ("june", "jun"), ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"),
    ("october", "oct"), ("november", "nov"), ("december", "dec"))) for name in names}
RELATIVE = (  # longest first, so "day after tomorrow" wins over "tomorrow"
    ("நாளை மறுநாள்", 2), ("day after tomorrow", 2), ("परसों", 2),
    ("tomorrow", 1), ("कल", 1), ("நாளை", 1), ("today", 0), ("tonight", 0), ("आज", 0), ("இன்று", 0),
)
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DMY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")  # day first, as in India
IN_N = re.compile(r"\bin\s+(\d{1,3})\s+(day|days|week|weeks)\b")
DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)\.?(?:,?\s+(\d{4}))?\b")
MONTH_DAY = re.compile(r"\b([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b")


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf"\b{re.escape(word)}\b", text) is not None
    return word in text  # Indic words: no ASCII word boundaries


def _dated(day: int, month: int, year: str | None, today: date) -> date | None:
    try:
        found = date(int(year) if year else today.year, month, day)
    except ValueError:
        return None
    if not year and found < today:
        found = found.replace(year=today.year + 1)
    return found


def _calendar_date(text: str, today: date) -> date | None:
    if m := ISO.search(text):
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    if m := DMY.search(text):
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    for m in DAY_MONTH.finditer(text):
        if m[2] in MONTHS:
            return _dated(int(m[1]), MONTHS[m[2]], m[3], today)
    for m in MONTH_DAY.finditer(text):
        if m[1] in MONTHS:
            return _dated(int(m[2]), MONTHS[m[1]], m[3], today)
    return None


def read_due(words: str | None, today: date) -> date | None:
    if not words or not words.strip():
        return None
    text = words.casefold().strip()
    found = _calendar_date(text, today)
    if found is None and (m := IN_N.search(text)):
        n = int(m[1])
        found = today + timedelta(days=n * (7 if m[2].startswith("week") else 1))
    if found is None:
        found = next((today + timedelta(days=d) for word, d in RELATIVE if _has(text, word)), None)
    if found is None:
        for weekday, names in WEEKDAYS.items():
            if any(_has(text, n) for n in names):
                ahead = (weekday - today.weekday()) % 7
                if _has(text, "next") and ahead == 0:
                    ahead = 7
                found = today + timedelta(days=ahead)
                break
    return found if found is not None and found >= today else None
