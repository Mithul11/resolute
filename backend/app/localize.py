"""The summary in Indian languages.

Hindi and Tamil use fixed sentences written and approved by a person: no model and
no Mayura. Code picks each sentence (1 month, N months, never) and fills in every
number, so no English category or month word is left in them.

The other eight languages Sarvam covers get the English summary translated by
Mayura, shown with a "machine translated" label and the English beside it.
"""

from __future__ import annotations

from decimal import Decimal

from app.narrate import format_inr, top_expenses

NAMES = {
    "en-IN": "English", "hi-IN": "Hindi", "bn-IN": "Bengali", "gu-IN": "Gujarati",
    "kn-IN": "Kannada", "ml-IN": "Malayalam", "mr-IN": "Marathi", "od-IN": "Odia",
    "pa-IN": "Punjabi", "ta-IN": "Tamil", "te-IN": "Telugu",
}
INDIAN = frozenset(NAMES) - {"en-IN"}
FIXED_SENTENCES = frozenset({"hi-IN", "ta-IN"})
MACHINE_LABEL = "Machine translated. The English summary:"

CATEGORIES = {
    "hi-IN": {"Rent": "किराया", "Groceries": "किराना", "Food delivery": "फ़ूड डिलीवरी",
              "Shopping": "खरीदारी", "Transport": "यात्रा", "Bills": "बिल", "Family": "परिवार",
              "Subscriptions": "सब्सक्रिप्शन", "Bank charges": "बैंक शुल्क",
              "Entertainment": "मनोरंजन", "Other": "अन्य"},
    "ta-IN": {"Rent": "வாடகை", "Groceries": "மளிகை", "Food delivery": "உணவு டெலிவரி",
              "Shopping": "ஷாப்பிங்", "Transport": "போக்குவரத்து", "Bills": "பில்கள்",
              "Family": "குடும்பம்", "Subscriptions": "சந்தாக்கள்", "Bank charges": "வங்கிக் கட்டணம்",
              "Entertainment": "பொழுதுபோக்கு", "Other": "மற்றவை"},
}
AND = {"hi-IN": "और", "ta-IN": "மற்றும்"}

SENTENCES = {
    "hi-IN": {
        "intro": "आप हर महीने {monthly_income} कमाते हैं और {monthly_spend} खर्च करते हैं, "
                 "यानी {monthly_surplus} बचते हैं।",
        "top": "आपके सबसे बड़े खर्च हैं: {top_expenses}।",
        "goal": "आपके लक्ष्य के लिए {price} चाहिए, जिसमें से {remaining} जुटाने बाकी हैं।",
        "nothing": "अगर कुछ न बदलें, तो हर महीने {change_nothing_monthly} बचाकर {months} महीने लगेंगे।",
        "nothing_one": "अगर कुछ न बदलें, तो हर महीने {change_nothing_monthly} बचाकर 1 महीना लगेगा।",
        "nothing_never": "अगर कुछ न बदलें, तो यह लक्ष्य पूरा नहीं होगा।",
        "cut": "अगर हर महीने {cut_total} का खर्च घटाएँ, तो हर महीने {cut_spending_monthly} बचेंगे "
               "और {months} महीने लगेंगे।",
        "cut_one": "अगर हर महीने {cut_total} का खर्च घटाएँ, तो हर महीने {cut_spending_monthly} बचेंगे "
                   "और 1 महीना लगेगा।",
        "cut_never": "इतनी कटौती के बाद भी यह लक्ष्य पूरा नहीं होगा।",
        "emi": "EMI पर, {emi_rate} सालाना ब्याज के साथ, {tenure} महीने तक हर महीने {emi_monthly} "
               "देने होंगे। कुल {emi_total_paid} देने होंगे, जिसमें {emi_extra_interest} ब्याज है।",
        "fits": "यह EMI आपकी मासिक बचत में आ जाती है।",
        "not_fits": "यह EMI आपकी मासिक बचत से ज़्यादा है।",
    },
    "ta-IN": {
        "intro": "நீங்கள் மாதம் {monthly_income} சம்பாதிக்கிறீர்கள், {monthly_spend} செலவு "
                 "செய்கிறீர்கள்; {monthly_surplus} மீதம் இருக்கிறது.",
        "top": "உங்கள் பெரிய செலவுகள்: {top_expenses}.",
        "goal": "உங்கள் இலக்கிற்கு {price} தேவை; இன்னும் {remaining} சேர்க்க வேண்டும்.",
        "nothing": "எதையும் மாற்றாமல் மாதம் {change_nothing_monthly} சேமித்தால், {months} மாதங்கள் ஆகும்.",
        "nothing_one": "எதையும் மாற்றாமல் மாதம் {change_nothing_monthly} சேமித்தால், 1 மாதம் ஆகும்.",
        "nothing_never": "எதையும் மாற்றாவிட்டால், இந்த இலக்கை அடைய முடியாது.",
        "cut": "மாதம் {cut_total} செலவைக் குறைத்தால், மாதம் {cut_spending_monthly} சேமிக்கலாம்; "
               "{months} மாதங்கள் ஆகும்.",
        "cut_one": "மாதம் {cut_total} செலவைக் குறைத்தால், மாதம் {cut_spending_monthly} சேமிக்கலாம்; "
                   "1 மாதம் ஆகும்.",
        "cut_never": "இவ்வளவு செலவைக் குறைத்தாலும், இந்த இலக்கை அடைய முடியாது.",
        "emi": "EMI-யில் வாங்கினால், ஆண்டுக்கு {emi_rate} வட்டியில், {tenure_words}, ஒவ்வொரு "
               "மாதமும் {emi_monthly} கட்ட வேண்டும். மொத்தம் {emi_total_paid}; அதில் வட்டி "
               "{emi_extra_interest}.",
        "fits": "இந்த EMI உங்கள் மாத மீதத்திற்குள் அடங்கும்.",
        "not_fits": "இந்த EMI உங்கள் மாத மீதத்தை விட அதிகம்.",
    },
}


def normalise(code: str | None) -> str:
    """A language code as Sarvam spells it: "hi" or "HI-in" -> "hi-IN", "or-IN" -> "od-IN"."""
    if not code:
        return "en-IN"
    base = code.strip().replace("_", "-").split("-")[0].lower()
    base = "od" if base == "or" else base
    tag = f"{base}-IN"
    return tag if tag in NAMES else code


def _list(items: list[str], language: str) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {AND[language]} " + items[-1]


def _plan(s: dict[str, str], key: str, months: int | None, values: dict[str, str]) -> str:
    if months is None:
        return s[f"{key}_never"]
    return (s[f"{key}_one"] if months == 1 else s[key]).format(months=months, **values)


def fixed_summary(language: str, analysis: dict, futures: dict, inputs: dict) -> str:
    """The approved Hindi or Tamil summary, every number filled in by code."""
    s, words = SENTENCES[language], CATEGORIES[language]
    d, emi = Decimal, futures["emi"]
    top = top_expenses(analysis)
    tenure = int(emi["tenure_months"])
    values = {
        "monthly_income": format_inr(d(analysis["monthly_income"])),
        "monthly_spend": format_inr(d(analysis["monthly_spend"])),
        "monthly_surplus": format_inr(d(analysis["monthly_surplus"])),
        "top_expenses": _list([f"{words.get(n, n)} ({format_inr(a)})" for n, a in top], language)
                        if top else "",
        "price": format_inr(d(inputs["price"])),
        "remaining": format_inr(d(futures["remaining"])),
        "change_nothing_monthly": format_inr(d(futures["change_nothing"]["monthly"])),
        "cut_total": format_inr(d(futures["cut_spending"]["total_cut"])),
        "cut_spending_monthly": format_inr(d(futures["cut_spending"]["monthly"])),
        "emi_rate": f"{d(emi['annual_rate_percent']).normalize():f}%",
        "tenure": str(tenure),
        "tenure_words": "1 மாதம்" if tenure == 1 else f"{tenure} மாதங்கள்",
        "emi_monthly": format_inr(d(emi["emi"])),
        "emi_total_paid": format_inr(d(emi["total_paid"])),
        "emi_extra_interest": format_inr(d(emi["extra_interest"])),
    }
    parts = [s["intro"].format(**values)]
    if top:
        parts.append(s["top"].format(**values))
    parts += [
        s["goal"].format(**values),
        _plan(s, "nothing", futures["change_nothing"]["months"], values),
        _plan(s, "cut", futures["cut_spending"]["months"], values),
        s["emi"].format(**values),
        s["fits"] if emi["fits_in_surplus"] else s["not_fits"],
    ]
    return " ".join(parts)


def machine_translated(translated: str, english: str) -> str:
    """A Mayura translation, labelled, with the English it came from beside it."""
    return f"{translated}\n\n{MACHINE_LABEL}\n{english}"
