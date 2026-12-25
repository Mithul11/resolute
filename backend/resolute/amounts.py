"""Money facts from the user's own words (G1, CLAUDE.md rule 1).

The LLM may only point: price_text and saved_text are copies of the user's
words. Code checks that the text really is in the goal and reads the number
itself. With no price pointer the price is always asked for, and a pointer at
income or a monthly amount is refused. Without a saved pointer, code reads only
amounts marked as money (₹, Rs, rupees, a unit such as k, lakh or हज़ार, or a
comma) next to words such as "saved". Anything unclear sets `problem`, a
question for the user. Nothing is guessed.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from pydantic import BaseModel

DEFAULT_SAVED = Decimal("0")
DEFAULT_RATE = Decimal("16")
DEFAULT_TENURE = 12

# Thousand, lakh and crore in English, romanised Hindi and the 10 Indian languages
# Bulbul supports (bn, gu, hi, kn, ml, mr, od, pa, ta, te). Indic words are stems,
# because suffixes attach to them (లక్షల, લાખની) and \b does not work around vowel signs.
UNIT_WORDS: dict[int, tuple[str, ...]] = {
    1_000: (r"k\b", r"thousand\b", r"hazaa?r\b", r"hajaa?r\b", r"aa?yiram\b", r"saa?vira\b",
            r"veyyi\b", "हज\u093c?ार", "হাজার", "ஆயிர", "వేల", "వెయ్య", "ಸಾವಿರ", "ആയിര",
            "હજાર", "ਹਜ\u0a3c?ਾਰ", "ହଜାର"),
    100_000: (r"lakhs?\b", r"laakh\b", r"lacs?\b", "लाख", "লাখ", "লক্ষ", "இ?லட்ச", "లక్ష", "ಲಕ್ಷ",
              "ലക്ഷ", "લાખ", "ਲੱਖ", "ଲକ୍ଷ"),
    10_000_000: (r"crores?\b", r"cr\b", r"karod\b", r"karor\b", "करोड", "কোটি", "கோடி", "కోటి",
                 "ಕೋಟಿ", "കോടി", "કરોડ", "ਕਰੋੜ", "କୋଟି"),
}
UNIT_TABLE = [(re.compile(w), mult) for mult, words in UNIT_WORDS.items() for w in words]
UNIT = "|".join(w for words in UNIT_WORDS.values() for w in words)
CUR_BEFORE = r"(?:₹|\brs\.?|\binr\b)"
CUR_AFTER = (r"(?:rupees?\b|rupa[iy]y?e\b|rupay\b|rs\b|inr\b|रुप|রুপ|টাকা|ரூபா|రూపా|ರೂಪಾ|രൂപ|"
             r"રૂપિ|ਰੁਪ|ଟଙ୍କ)")
NUM = r"\d+(?:,\d+)*(?:\.\d+)?"

MONEY = re.compile(
    rf"(?P<cur>{CUR_BEFORE})?\s*(?P<num>{NUM})(?:\s*(?P<unit>{UNIT}))?(?P<cur2>\s*{CUR_AFTER})?")
RANGE = re.compile(rf"{NUM}\s*(?:{UNIT})?\s*(?:-|–|—|\bto\b|\bor\b|\bse\b|से)\s*{CUR_BEFORE}?\s*{NUM}")
NOT_MONEY_AFTER = re.compile(r"\s*(?:%|percent|per cent|months?|mos?\b|years?|yrs?|days?|weeks?)")
MONTHLY_AFTER = re.compile(
    r"\s*(?:(?:a|per|each|every|/|har|prati|प्रति|हर)\s*)?"
    r"(?:month|mo\b|mahin|mahine|महीन|महिन|माह|মাস|மாத|నెల|ತಿಂಗಳ|മാസ|મહિન|ਮਹੀਨ|ମାସ)"
    r"|\s*(?:monthly|p\.?m\.?\b)")
# Salary and income words in English, romanised Hindi and the 10 Bulbul languages.
INCOME_WORDS = (
    r"\bearn|\bsalary|\bincome|\bstipend|\bkama[a-z]*|\btankh?wah|\bpagaa?r|\bvetan|"
    "सैलरी|वेतन|तनख\u093c?्?वाह|कमा|आमदनी|पगार|বেতন|মাইনে|சம்பள|ஊதிய|జీత|ಸಂಬಳ|ശമ്പള|"
    "પગાર|આવક|ਤਨਖ\u0a3c?ਾਹ|ਕਮਾ|ଦରମା|ବେତନ")
INCOME_BEFORE = re.compile(rf"(?:{INCOME_WORDS})")
INCOME_AFTER = re.compile(rf"\s*(?:{INCOME_WORDS})")
SAVED_BEFORE = re.compile(
    r"(?:\bsaved|\balready(?:\s+have)?|\bsavings(?:\s+of)?|\bhave(?:\s+saved)?|\bgot)\s*(?:of\s*)?$")
SAVED_AFTER = re.compile(r"\s*(?:saved|already saved|in savings)\b")
RATE = re.compile(rf"(?P<num>{NUM})\s*(?:%|percent\b|per cent\b)")
TENURE = re.compile(r"(?P<num>\d+)\s*-?\s*(?P<unit>months?|mos?|years?|yrs?)\b")
TENURE_RANGE = re.compile(r"\d+\s*(?:-|–|—|\bto\b|\bor\b)\s*\d+\s*-?\s*(?:months?|mos?|years?|yrs?)\b")
EMI_WORDS = re.compile(r"\b(?:emi|emis|loan|instal+ments?|tenure|no.cost)\b")

ASK_PRICE = "What is the price? Please say it in your goal, for example ₹60,000 or 60k."
ASK_ONE_PRICE = "Please give one price, not a range or a choice. What is the price?"
ASK_SAVED = "How much have you already saved? Please say it once, for example ₹10,000 or 10k."


class Money(BaseModel):
    value: Decimal
    start: int
    end: int
    saved: bool = False
    monthly: bool = False
    income: bool = False
    in_range: bool = False


class GoalFacts(BaseModel):
    target: Decimal | None
    already_saved: Decimal
    annual_rate_percent: Decimal
    tenure_months: int
    defaults: list[str]  # names of the values that came from code defaults
    problem: str | None = None  # a question for the user; set when something is unclear


def ascii_digits(text: str) -> str:
    """Devanagari and other Unicode digits become 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def normalise(text: str) -> str:
    """NFC, ASCII digits, single spaces, case-folded. Both goal and pointers go through this."""
    return " ".join(ascii_digits(unicodedata.normalize("NFC", text)).casefold().split())


def _whole(value: Decimal) -> Decimal:
    return value.to_integral_value() if value == value.to_integral_value() else value


def _multiplier(unit: str) -> int:
    return next((mult for pattern, mult in UNIT_TABLE if pattern.match(unit)), 1)


def parse_money(text: str, *, allow_bare: bool = False) -> list[Money]:
    """Amounts in already-normalised or raw text. Bare numbers count only with allow_bare."""
    text = normalise(text)
    ranges = [m.span() for m in RANGE.finditer(text)]
    found: list[Money] = []
    for m in MONEY.finditer(text):
        num, unit = m.group("num"), m.group("unit") or ""
        marked = bool(m.group("cur") or m.group("cur2") or unit or "," in num)
        if not marked and (not allow_bare or NOT_MONEY_AFTER.match(text, m.end())):
            continue
        value = Decimal(num.replace(",", "")) * _multiplier(unit)
        if value <= 0:
            continue
        before, after = text[max(0, m.start() - 25):m.start()], text[m.end():]
        found.append(Money(
            value=_whole(value), start=m.start(), end=m.end(),
            saved=bool(SAVED_BEFORE.search(before) or SAVED_AFTER.match(after)),
            monthly=bool(MONTHLY_AFTER.match(after)),
            income=bool(INCOME_BEFORE.search(before[-15:]) or INCOME_AFTER.match(after)),
            in_range=any(s < m.end() and m.start() < e for s, e in ranges),
        ))
    return found


def read_pointer(goal: str, pointer: str, *, ask: str, ask_one: str) -> tuple[Decimal | None, str | None]:
    """Read the amount in `pointer`, which must be a copy of words in the goal."""
    goal, text = normalise(goal), normalise(pointer)
    at = goal.find(text) if text else -1
    if at < 0:
        return None, f"I couldn't find that amount in your words. {ask}"
    end = at + len(text)
    if RANGE.search(text) or any(s < end and at < e for s, e in (r.span() for r in RANGE.finditer(goal))):
        return None, ask_one
    amounts = parse_money(text, allow_bare=True)
    values = {m.value for m in amounts}
    if len(values) != 1:
        return None, ask if not values else ask_one
    if any(m.monthly for m in amounts) or MONTHLY_AFTER.match(goal, end):
        return None, f"That looks like a monthly amount, not a total. {ask}"
    if _is_income(goal, at, end):
        return None, f"That looks like your income, not a price. {ask}"
    return values.pop(), None


def _is_income(goal: str, start: int, end: int) -> bool:
    """Income words in the gap since the previous amount (at most 30 characters),
    or straight after this amount ("32 हज़ार कमाता", "32k salary")."""
    previous_end = max((m.end for m in parse_money(goal, allow_bare=True) if m.end <= start), default=0)
    gap = goal[max(previous_end, start - 30):start]
    return bool(INCOME_BEFORE.search(gap) or INCOME_AFTER.match(goal, end))


def extract_facts(text: str, *, price_text: str | None = None,
                  saved_text: str | None = None) -> GoalFacts:
    goal = normalise(text)
    money = parse_money(goal)
    if price_text is None:
        target, problem = None, ASK_PRICE
    else:
        target, problem = read_pointer(goal, price_text, ask=ASK_PRICE, ask_one=ASK_ONE_PRICE)

    if saved_text is not None:
        saved, saved_problem = read_pointer(goal, saved_text, ask=ASK_SAVED, ask_one=ASK_SAVED)
    else:
        found = sorted({m.value for m in money if m.saved and not m.monthly})
        saved, saved_problem = (found[0], None) if len(found) == 1 else (None, ASK_SAVED if found else None)

    rates = sorted({_whole(Decimal(m.group("num").replace(",", ""))) for m in RATE.finditer(goal)})
    tenures: set[int] = set()
    if EMI_WORDS.search(goal):
        for m in TENURE.finditer(goal):
            n = int(m.group("num"))
            tenures.add(n * 12 if m.group("unit").startswith("y") else n)

    problem = problem or saved_problem
    if not problem and len(rates) > 1:
        problem = "I found more than one interest rate. Which one should I use? Please say it once."
    if not problem and (len(tenures) > 1 or (EMI_WORDS.search(goal) and TENURE_RANGE.search(goal))):
        problem = "I found more than one EMI length. How many months? Please say it once."

    defaults = [name for name, given in (("already_saved", saved is not None),
                                         ("annual_rate_percent", len(rates) == 1),
                                         ("tenure_months", len(tenures) == 1)) if not given]
    return GoalFacts(
        target=target,
        already_saved=saved if saved is not None else DEFAULT_SAVED,
        annual_rate_percent=rates[0] if len(rates) == 1 else DEFAULT_RATE,
        tenure_months=next(iter(tenures)) if len(tenures) == 1 else DEFAULT_TENURE,
        defaults=defaults,
        problem=problem,
    )
