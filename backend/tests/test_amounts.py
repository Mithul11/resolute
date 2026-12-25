"""Amounts come from the user's words or from code defaults, never from the LLM."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.amounts import DEFAULT_RATE, DEFAULT_SAVED, DEFAULT_TENURE, extract_facts, parse_money


@pytest.mark.parametrize(
    "text, target",
    [
        ("I want a ₹60,000 laptop", "60000"),
        ("I want a 60k laptop", "60000"),
        ("I want a 60K laptop", "60000"),
        ("laptop for 60 thousand", "60000"),
        ("a bike for 1.2 lakh", "120000"),
        ("a bike for 1.2 lakhs", "120000"),
        ("a bike for ₹1,20,000", "120000"),
        ("phone worth Rs. 25000", "25000"),
        ("phone worth 25,000 rupees", "25000"),
        ("a ₹६०,००० laptop", "60000"),
        ("a flat for 1 crore", "10000000"),
        ("I have to buy a 60k laptop", "60000"),
    ],
)
def test_target_amount_from_words(text, target):
    facts = extract_facts(text)
    assert facts.problem is None, facts.problem
    assert facts.target == D(target)


def test_defaults_when_not_said():
    facts = extract_facts("I want a ₹60,000 laptop")
    assert facts.already_saved == DEFAULT_SAVED == D("0")
    assert facts.annual_rate_percent == DEFAULT_RATE == D("16")
    assert facts.tenure_months == DEFAULT_TENURE == 12
    assert facts.defaults == ["already_saved", "annual_rate_percent", "tenure_months"]


def test_values_from_the_users_words():
    facts = extract_facts("I want a ₹60,000 laptop. I have saved 10k. EMI at 14% for 9 months")
    assert (facts.target, facts.already_saved) == (D("60000"), D("10000"))
    assert (facts.annual_rate_percent, facts.tenure_months) == (D("14"), 9)
    assert facts.defaults == []


def test_emi_years_become_months():
    assert extract_facts("₹60,000 laptop on a loan for 2 years").tenure_months == 24


def test_months_without_emi_are_a_deadline_not_a_tenure():
    facts = extract_facts("Save for a ₹60,000 laptop in 10 months")
    assert facts.tenure_months == 12 and "tenure_months" in facts.defaults


@pytest.mark.parametrize(
    "text",
    [
        "I want a laptop",
        "I want a laptop for 60",            # too small to be a price, no currency
        "a laptop for 60k or 80k",           # two prices
        "a laptop by December 2027",         # a year is not a price
        "₹60,000 laptop at 12% or 14% EMI",  # two rates
    ],
)
def test_unclear_amounts_stop_and_ask(text):
    facts = extract_facts(text)
    assert facts.problem
    assert "?" in facts.problem or "Please" in facts.problem


def test_unclear_price_is_never_guessed():
    facts = extract_facts("a laptop for 60k or 80k")
    assert facts.target is None


@pytest.mark.parametrize(
    "text, values",
    [
        ("₹1,20,000 and 60k", ["120000", "60000"]),
        ("16% for 12 months", []),
        ("in 2027", []),
    ],
)
def test_parse_money(text, values):
    assert [str(m.value) for m in parse_money(text)] == values


# ---------- bare numbers are never a price on their own ----------

@pytest.mark.parametrize("text", ["I want an RTX 4060 laptop", "I want a Dell 5430",
                                  "I want a 60000 laptop"])
def test_bare_number_is_not_a_price(text):
    facts = extract_facts(text)
    assert facts.target is None and facts.problem


def test_bare_number_is_a_price_when_price_text_points_to_it():
    facts = extract_facts("I want a 60000 laptop", price_text="60000")
    assert facts.problem is None and facts.target == D("60000")


# ---------- income and monthly amounts are not prices ----------

@pytest.mark.parametrize("text", ["I earn 32k a month and want a 60k laptop",
                                  "₹60,000 laptop, save 5000 a month",
                                  "₹60,000 laptop, I can save ₹5,000 per month",
                                  "My salary is ₹32,000 and I want a ₹60,000 laptop"])
def test_monthly_and_income_amounts_are_not_the_price(text):
    facts = extract_facts(text)
    assert facts.problem is None, facts.problem
    assert facts.target == D("60000")


def test_price_text_pointing_at_a_monthly_amount_asks():
    facts = extract_facts("I earn 32k a month and want a 60k laptop", price_text="32k")
    assert facts.target is None and facts.problem


# ---------- price_text: the LLM points, code reads ----------

def test_price_text_is_parsed_by_code():
    facts = extract_facts("I earn 32k a month and want a 60k laptop", price_text="60k laptop")
    assert facts.target == D("60000")


@pytest.mark.parametrize("price_text", ["₹55,000", "laptop", "60k or 80k", "  "])
def test_price_text_not_in_the_goal_or_unreadable_asks(price_text):
    facts = extract_facts("I want a ₹60,000 laptop", price_text=price_text)
    assert facts.target is None and facts.problem


def test_price_text_match_ignores_case_spacing_and_digit_script():
    facts = extract_facts("I want a ₹६०,००० LAPTOP", price_text="₹60,000  laptop")
    assert facts.target == D("60000")


def test_saved_text_is_parsed_by_code():
    facts = extract_facts("I want a 60k laptop and I have 10k", price_text="60k", saved_text="10k")
    assert (facts.target, facts.already_saved) == (D("60000"), D("10000"))
    assert "already_saved" not in facts.defaults


def test_saved_text_not_in_the_goal_asks():
    facts = extract_facts("I want a 60k laptop", price_text="60k", saved_text="5k")
    assert facts.problem and facts.already_saved == DEFAULT_SAVED


# ---------- ranges ----------

@pytest.mark.parametrize("text", ["I want a 60-70k laptop", "a laptop for ₹60,000 to ₹70,000",
                                  "a laptop for 60–70 thousand"])
def test_a_range_asks_for_one_price(text):
    facts = extract_facts(text)
    assert facts.target is None and "one price" in facts.problem


def test_a_range_in_price_text_asks_for_one_price():
    facts = extract_facts("I want a 60-70k laptop", price_text="60-70k")
    assert facts.target is None and "one price" in facts.problem


# ---------- the 10 Indian languages Bulbul supports, and romanised forms ----------

@pytest.mark.parametrize(
    "text, target",
    [
        ("मुझे 60 हज़ार का लैपटॉप चाहिए", "60000"),          # Hindi, nukta
        ("मुझे 60 हजार का लैपटॉप चाहिए", "60000"),           # Hindi, no nukta
        ("मला 1.2 लाख रुपयांचा लॅपटॉप हवा", "120000"),       # Marathi
        ("আমি ৬০ হাজার টাকার ল্যাপটপ চাই", "60000"),        # Bengali, Bengali digits
        ("আমি 1.2 লাখ টাকার বাইক চাই", "120000"),
        ("எனக்கு 60 ஆயிரம் ரூபாய் லேப்டாப் வேண்டும்", "60000"),  # Tamil
        ("1.2 லட்சம் ரூபாய் பைக்", "120000"),
        ("నాకు 60 వేల రూపాయల ల్యాప్‌టాప్ కావాలి", "60000"),    # Telugu
        ("1.2 లక్షల బైక్", "120000"),
        ("ನನಗೆ 60 ಸಾವಿರ ರೂಪಾಯಿ ಲ್ಯಾಪ್‌ಟಾಪ್ ಬೇಕು", "60000"),   # Kannada
        ("1.2 ಲಕ್ಷ ಬೈಕ್", "120000"),
        ("എനിക്ക് 60 ആയിരം രൂപയുടെ ലാപ്ടോപ്പ് വേണം", "60000"),  # Malayalam
        ("1.2 ലക്ഷം രൂപയുടെ ബൈക്ക്", "120000"),
        ("મારે 60 હજાર રૂપિયાનું લેપટોપ જોઈએ", "60000"),       # Gujarati
        ("1.2 લાખની બાઇક", "120000"),
        ("ਮੈਨੂੰ 60 ਹਜ਼ਾਰ ਰੁਪਏ ਦਾ ਲੈਪਟਾਪ ਚਾਹੀਦਾ", "60000"),     # Punjabi
        ("1.2 ਲੱਖ ਦੀ ਬਾਈਕ", "120000"),
        ("ମୋତେ 60 ହଜାର ଟଙ୍କାର ଲାପଟପ ଦରକାର", "60000"),         # Odia
        ("1.2 ଲକ୍ଷ ଟଙ୍କାର ବାଇକ", "120000"),
        ("mujhe 60 hazar ka laptop chahiye", "60000"),       # romanised
        ("60 hazaar ka laptop", "60000"),
        ("60 hajar ka laptop", "60000"),
        ("1.2 lakh ki bike", "120000"),
        ("1 lac ki bike", "100000"),
        ("2 karod ka flat", "20000000"),
    ],
)
def test_thousand_and_lakh_in_indian_languages(text, target):
    facts = extract_facts(text)
    assert facts.problem is None, facts.problem
    assert facts.target == D(target)


@pytest.mark.parametrize("text", ["₹60,000 laptop, EMI 12 to 18 months", "₹60,000 laptop on 9-12 month EMI"])
def test_an_emi_length_range_asks(text):
    facts = extract_facts(text)
    assert facts.problem and "EMI length" in facts.problem
