"""Hindi and Tamil summaries from fixed, approved sentences; the other eight via Mayura.

Fakes only. The Hindi and Tamil text must hold no English category or month word,
and must never come from the model or from Mayura.
"""

from __future__ import annotations

import re

import pytest

from app.categories import CATEGORIES as ENGLISH_CATEGORIES
from app.localize import CATEGORIES, FIXED_SENTENCES, INDIAN, fixed_summary, normalise
from app.mayura import LANGUAGES
from tests.test_graph import GOAL, GOOD_PLAN, FakeSarvam, run_goal

ANALYSIS = {"monthly_income": "85000", "monthly_spend": "62000", "monthly_surplus": "23000",
            "top_categories": [["Rent", "22000"], ["Groceries", "9000"], ["Food delivery", "6500"],
                               ["Shopping", "4000"]],
            "recurring_subscriptions": []}
INPUTS = {"price": "60000", "already_saved": "0"}


def futures(nothing=3, cut=2, tenure=12, fits=True):
    return {"remaining": "60000",
            "change_nothing": {"monthly": "23000", "months": nothing},
            "cut_spending": {"monthly": "27000", "months": cut, "total_cut": "4000"},
            "emi": {"emi": "5300.5", "tenure_months": tenure, "annual_rate_percent": "11.50",
                    "extra_interest": "3606", "total_paid": "63606", "fits_in_surplus": fits},
            "notes": []}


HINDI = ("आप हर महीने ₹85,000 कमाते हैं और ₹62,000 खर्च करते हैं, यानी ₹23,000 बचते हैं। "
         "आपके सबसे बड़े खर्च हैं: किराया (₹22,000), किराना (₹9,000) और फ़ूड डिलीवरी (₹6,500)। "
         "आपके लक्ष्य के लिए ₹60,000 चाहिए, जिसमें से ₹60,000 जुटाने बाकी हैं। "
         "अगर कुछ न बदलें, तो हर महीने ₹23,000 बचाकर 3 महीने लगेंगे। "
         "अगर हर महीने ₹4,000 का खर्च घटाएँ, तो हर महीने ₹27,000 बचेंगे और 2 महीने लगेंगे। "
         "EMI पर, 11.5% सालाना ब्याज के साथ, 12 महीने तक हर महीने ₹5,300.50 देने होंगे। "
         "कुल ₹63,606 देने होंगे, जिसमें ₹3,606 ब्याज है। यह EMI आपकी मासिक बचत में आ जाती है।")
TAMIL = ("நீங்கள் மாதம் ₹85,000 சம்பாதிக்கிறீர்கள், ₹62,000 செலவு செய்கிறீர்கள்; ₹23,000 மீதம் இருக்கிறது. "
         "உங்கள் பெரிய செலவுகள்: வாடகை (₹22,000), மளிகை (₹9,000) மற்றும் உணவு டெலிவரி (₹6,500). "
         "உங்கள் இலக்கிற்கு ₹60,000 தேவை; இன்னும் ₹60,000 சேர்க்க வேண்டும். "
         "எதையும் மாற்றாமல் மாதம் ₹23,000 சேமித்தால், 3 மாதங்கள் ஆகும். "
         "மாதம் ₹4,000 செலவைக் குறைத்தால், மாதம் ₹27,000 சேமிக்கலாம்; 2 மாதங்கள் ஆகும். "
         "EMI-யில் வாங்கினால், ஆண்டுக்கு 11.5% வட்டியில், 12 மாதங்கள், ஒவ்வொரு மாதமும் ₹5,300.50 கட்ட வேண்டும். "
         "மொத்தம் ₹63,606; அதில் வட்டி ₹3,606. இந்த EMI உங்கள் மாத மீதத்திற்குள் அடங்கும்.")

ENGLISH_WORDS = re.compile(r"\b(?:months?|and|never|" + "|".join(map(re.escape, ENGLISH_CATEGORIES))
                           + r")\b", re.IGNORECASE)


def english_left(text: str) -> list[str]:
    return ENGLISH_WORDS.findall(text)


def test_the_approved_sentences_are_used_word_for_word():
    assert fixed_summary("hi-IN", ANALYSIS, futures(), INPUTS) == HINDI
    assert fixed_summary("ta-IN", ANALYSIS, futures(), INPUTS) == TAMIL


@pytest.mark.parametrize("language, one, never_nothing, never_cut, emi_one", [
    ("hi-IN", "बचाकर 1 महीना लगेगा।", "अगर कुछ न बदलें, तो यह लक्ष्य पूरा नहीं होगा।",
     "इतनी कटौती के बाद भी यह लक्ष्य पूरा नहीं होगा।", "1 महीने तक"),
    ("ta-IN", "சேமித்தால், 1 மாதம் ஆகும்.", "எதையும் மாற்றாவிட்டால், இந்த இலக்கை அடைய முடியாது.",
     "இவ்வளவு செலவைக் குறைத்தாலும், இந்த இலக்கை அடைய முடியாது.", "வட்டியில், 1 மாதம்,"),
])
def test_one_month_and_never(language, one, never_nothing, never_cut, emi_one):
    text = fixed_summary(language, ANALYSIS, futures(nothing=1, cut=1, tenure=1), INPUTS)
    assert one in text and emi_one in text
    assert "1 महीने लगेंगे" not in text and "1 மாதங்கள்" not in text
    if language == "hi-IN":
        assert "बचेंगे और 1 महीना लगेगा।" in text
    else:
        assert "சேமிக்கலாம்; 1 மாதம் ஆகும்." in text
    never = fixed_summary(language, ANALYSIS, futures(nothing=None, cut=None), INPUTS)
    assert never_nothing in never and never_cut in never


@pytest.mark.parametrize("language", sorted(FIXED_SENTENCES))
@pytest.mark.parametrize("case", [{}, {"nothing": 1, "cut": 1, "tenure": 1}, {"nothing": None, "cut": None},
                                  {"fits": False}, {"nothing": 14, "cut": 9, "tenure": 24}])
def test_no_english_category_or_month_word_is_left(language, case):
    text = fixed_summary(language, ANALYSIS, futures(**case), INPUTS)
    assert english_left(text) == []


@pytest.mark.parametrize("language", sorted(FIXED_SENTENCES))
def test_every_category_has_a_name(language):
    assert set(CATEGORIES[language]) == set(ENGLISH_CATEGORIES)
    for name in ENGLISH_CATEGORIES:
        analysis = {**ANALYSIS, "top_categories": [[name, "5000"]]}
        text = fixed_summary(language, analysis, futures(), INPUTS)
        assert CATEGORIES[language][name] in text and english_left(text) == []


def test_emi_does_not_fit():
    assert "यह EMI आपकी मासिक बचत से ज़्यादा है।" in fixed_summary("hi-IN", ANALYSIS, futures(fits=False), INPUTS)
    assert "இந்த EMI உங்கள் மாத மீதத்தை விட அதிகம்." in fixed_summary(
        "ta-IN", ANALYSIS, futures(fits=False), INPUTS)


def test_ten_indian_languages_all_sarvam_supported():
    assert len(INDIAN) == 10 and INDIAN | {"en-IN"} == LANGUAGES


@pytest.mark.parametrize("code, want", [("hi", "hi-IN"), ("HI-in", "hi-IN"), ("or-IN", "od-IN"),
                                        ("od", "od-IN"), ("ta_IN", "ta-IN"), (None, "en-IN"),
                                        ("", "en-IN"), ("fr-FR", "fr-FR")])
def test_language_codes_are_normalised(code, want):
    assert normalise(code) == want


# ---------- end to end with fakes: no model summary, no Mayura ----------

@pytest.mark.parametrize("language, title, price_text, goal_text", [
    ("hi-IN", "लैपटॉप खरीदना", "60 हज़ार", "मुझे 60 हज़ार का लैपटॉप चाहिए"),
    ("ta-IN", "லேப்டாப் வாங்குதல்", "60 ஆயிரம்", "எனக்கு 60 ஆயிரம் ரூபாய் லேப்டாப் வேண்டும்"),
])
def test_hindi_and_tamil_runs_use_only_the_fixed_sentences(sample_bytes, language, title, price_text,
                                                           goal_text):
    goal = {**GOAL, "title": title, "language": language, "price_text": price_text}
    fake = FakeSarvam(GoalIntake=[goal], PlannerReply=[GOOD_PLAN])  # no SummaryReply, no /translate
    runner, events, _ = run_goal(fake, goal_text, sample_bytes)
    r = runner.result
    assert r["status"] == "done"
    assert "SummaryReply" not in fake.names() and "/translate" not in fake.names()
    assert r["summary"]["language"] == language and "machine_translated" not in r["summary"]
    assert r["message"].startswith(r["summary"]["text"])
    assert english_left(r["summary"]["text"]) == []
    written = [e["data"] for e in events if e["type"] == "summary_written"]
    assert written == [{"language": language, "how": "fixed sentences"}]
