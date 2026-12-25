"""Amounts come from the user's words or from code defaults, never from the LLM.

The LLM only points (price_text, saved_text); code checks the words are in the
goal and reads the number. With no price pointer, the price is always asked for.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from resolute.amounts import DEFAULT_RATE, DEFAULT_SAVED, DEFAULT_TENURE, extract_facts, parse_money


def price(text, pointer):
    return extract_facts(text, price_text=pointer)


@pytest.mark.parametrize(
    "text, pointer, target",
    [
        ("I want a ₹60,000 laptop", "₹60,000", "60000"),
        ("I want a 60k laptop", "60k", "60000"),
        ("I want a 60K laptop", "60K", "60000"),
        ("laptop for 60 thousand", "60 thousand", "60000"),
        ("a bike for 1.2 lakh", "1.2 lakh", "120000"),
        ("a bike for 1.2 lakhs", "1.2 lakhs", "120000"),
        ("a bike for ₹1,20,000", "₹1,20,000", "120000"),
        ("phone worth Rs. 25000", "Rs. 25000", "25000"),
        ("phone worth 25,000 rupees", "25,000 rupees", "25000"),
        ("a ₹६०,००० laptop", "₹६०,०००", "60000"),
        ("a flat for 1 crore", "1 crore", "10000000"),
        ("I have to buy a 60k laptop", "60k laptop", "60000"),
        ("I want a 60000 laptop", "60000", "60000"),  # bare, but the pointer names it
    ],
)
def test_price_read_by_code_from_the_pointer(text, pointer, target):
    facts = price(text, pointer)
    assert facts.problem is None, facts.problem
    assert facts.target == D(target)


# ---------- no pointer: always ask ----------

@pytest.mark.parametrize("text", [
    "I want a ₹60,000 laptop",              # even a clear price is not read without a pointer
    "I want a laptop",
    "I want an RTX 4060 laptop",
    "I want a Dell 5430",
    "मेरी सैलरी 32 हज़ार है, मुझे लैपटॉप चाहिए",  # only a salary
])
def test_no_price_pointer_always_asks(text):
    facts = extract_facts(text)
    assert facts.target is None and facts.problem and "price" in facts.problem.lower()


# ---------- the pointer must not be income or a monthly amount ----------

@pytest.mark.parametrize(
    "text, pointer",
    [
        ("I earn 32k a month and want a 60k laptop", "32k"),
        ("₹60,000 laptop, save 5000 a month", "5000"),
        ("My salary is ₹32,000 and I want a ₹60,000 laptop", "₹32,000"),
        ("₹60,000 laptop, I earn ₹32,000", "₹32,000"),
        ("meri salary 32 hazar hai, laptop chahiye", "32 hazar"),
        ("32k salary, laptop chahiye", "32k"),
        ("मेरी सैलरी 32 हज़ार है, मुझे लैपटॉप चाहिए", "32 हज़ार"),     # Hindi
        ("मेरा वेतन 32 हज़ार है", "32 हज़ार"),
        ("मैं 32 हज़ार कमाता हूँ", "32 हज़ार"),
        ("माझा पगार 32 हजार आहे", "32 हजार"),                     # Marathi
        ("আমার বেতন 32 হাজার", "32 হাজার"),                       # Bengali
        ("என் சம்பளம் 32 ஆயிரம்", "32 ஆயிரம்"),                    # Tamil
        ("నా జీతం 32 వేలు", "32 వేలు"),                             # Telugu
        ("ನನ್ನ ಸಂಬಳ 32 ಸಾವಿರ", "32 ಸಾವಿರ"),                        # Kannada
        ("എന്റെ ശമ്പളം 32 ആയിരം", "32 ആയിരം"),                      # Malayalam
        ("મારો પગાર 32 હજાર", "32 હજાર"),                           # Gujarati
        ("ਮੇਰੀ ਤਨਖ਼ਾਹ 32 ਹਜ਼ਾਰ", "32 ਹਜ਼ਾਰ"),                         # Punjabi
        ("ମୋ ଦରମା 32 ହଜାର", "32 ହଜାର"),                             # Odia
    ],
)
def test_pointer_at_income_or_a_monthly_amount_asks(text, pointer):
    facts = price(text, pointer)
    assert facts.target is None and facts.problem


@pytest.mark.parametrize(
    "text, pointer",
    [
        ("I earn 32k a month and want a 60k laptop", "60k"),
        ("₹60,000 laptop, save 5000 a month", "₹60,000"),
        ("My salary is ₹32,000 and I want a ₹60,000 laptop", "₹60,000"),
        ("₹60,000 laptop, I earn ₹32,000", "₹60,000"),
        ("मेरी सैलरी 32 हज़ार है और मुझे 60 हज़ार का लैपटॉप चाहिए", "60 हज़ार"),
    ],
)
def test_price_next_to_income_is_still_the_price(text, pointer):
    facts = price(text, pointer)
    assert facts.problem is None, facts.problem
    assert facts.target == D("60000")


# ---------- pointer must be real, readable and one value ----------

@pytest.mark.parametrize("pointer", ["₹55,000", "laptop", "60k or 80k", "  "])
def test_pointer_not_in_the_goal_or_unreadable_asks(pointer):
    facts = price("I want a ₹60,000 laptop", pointer)
    assert facts.target is None and facts.problem


def test_pointer_match_ignores_case_spacing_and_digit_script():
    assert price("I want a ₹६०,००० LAPTOP", "₹60,000  laptop").target == D("60000")


@pytest.mark.parametrize(
    "text, pointer",
    [("I want a 60-70k laptop", "60-70k"), ("I want a 60-70k laptop", "70k"),
     ("a laptop for ₹60,000 to ₹70,000", "₹60,000"), ("a laptop for 60–70 thousand", "70 thousand")],
)
def test_a_range_asks_for_one_price(text, pointer):
    facts = price(text, pointer)
    assert facts.target is None and "one price" in facts.problem


# ---------- saved, rate, months ----------

def test_defaults_when_not_said():
    facts = price("I want a ₹60,000 laptop", "₹60,000")
    assert facts.already_saved == DEFAULT_SAVED == D("0")
    assert facts.annual_rate_percent == DEFAULT_RATE == D("16")
    assert facts.tenure_months == DEFAULT_TENURE == 12
    assert facts.defaults == ["already_saved", "annual_rate_percent", "tenure_months"]


def test_values_from_the_users_words():
    facts = price("I want a ₹60,000 laptop. I have saved 10k. EMI at 14% for 9 months", "₹60,000")
    assert (facts.target, facts.already_saved) == (D("60000"), D("10000"))
    assert (facts.annual_rate_percent, facts.tenure_months) == (D("14"), 9)
    assert facts.defaults == []


def test_saved_text_is_parsed_by_code():
    facts = extract_facts("I want a 60k laptop and I have 10k", price_text="60k", saved_text="10k")
    assert (facts.target, facts.already_saved) == (D("60000"), D("10000"))
    assert "already_saved" not in facts.defaults


def test_saved_text_not_in_the_goal_asks():
    facts = extract_facts("I want a 60k laptop", price_text="60k", saved_text="5k")
    assert facts.problem and facts.already_saved == DEFAULT_SAVED


def test_emi_years_become_months():
    assert price("₹60,000 laptop on a loan for 2 years", "₹60,000").tenure_months == 24


def test_months_without_emi_are_a_deadline_not_a_tenure():
    facts = price("Save for a ₹60,000 laptop in 10 months", "₹60,000")
    assert facts.tenure_months == 12 and "tenure_months" in facts.defaults


@pytest.mark.parametrize("text", ["₹60,000 laptop at 12% or 14% EMI", "₹60,000 laptop, EMI 12 to 18 months",
                                  "₹60,000 laptop on 9-12 month EMI"])
def test_two_rates_or_an_emi_length_range_asks(text):
    facts = price(text, "₹60,000")
    assert facts.problem and "Please" in facts.problem


# ---------- the 10 Indian languages Bulbul supports, and romanised forms ----------

@pytest.mark.parametrize(
    "text, pointer, target",
    [
        ("मुझे 60 हज़ार का लैपटॉप चाहिए", "60 हज़ार", "60000"),          # Hindi, nukta
        ("मुझे 60 हजार का लैपटॉप चाहिए", "60 हजार", "60000"),           # Hindi, no nukta
        ("मला 1.2 लाख रुपयांचा लॅपटॉप हवा", "1.2 लाख", "120000"),       # Marathi
        ("আমি ৬০ হাজার টাকার ল্যাপটপ চাই", "৬০ হাজার", "60000"),        # Bengali digits
        ("আমি 1.2 লাখ টাকার বাইক চাই", "1.2 লাখ", "120000"),
        ("எனக்கு 60 ஆயிரம் ரூபாய் லேப்டாப் வேண்டும்", "60 ஆயிரம்", "60000"),  # Tamil
        ("1.2 லட்சம் ரூபாய் பைக்", "1.2 லட்சம்", "120000"),
        ("నాకు 60 వేల రూపాయల ల్యాప్‌టాప్ కావాలి", "60 వేల", "60000"),    # Telugu
        ("1.2 లక్షల బైక్", "1.2 లక్షల", "120000"),
        ("ನನಗೆ 60 ಸಾವಿರ ರೂಪಾಯಿ ಲ್ಯಾಪ್‌ಟಾಪ್ ಬೇಕು", "60 ಸಾವಿರ", "60000"),   # Kannada
        ("1.2 ಲಕ್ಷ ಬೈಕ್", "1.2 ಲಕ್ಷ", "120000"),
        ("എനിക്ക് 60 ആയിരം രൂപയുടെ ലാപ്ടോപ്പ് വേണം", "60 ആയിരം", "60000"),  # Malayalam
        ("1.2 ലക്ഷം രൂപയുടെ ബൈക്ക്", "1.2 ലക്ഷം", "120000"),
        ("મારે 60 હજાર રૂપિયાનું લેપટોપ જોઈએ", "60 હજાર", "60000"),       # Gujarati
        ("1.2 લાખની બાઇક", "1.2 લાખ", "120000"),
        ("ਮੈਨੂੰ 60 ਹਜ਼ਾਰ ਰੁਪਏ ਦਾ ਲੈਪਟਾਪ ਚਾਹੀਦਾ", "60 ਹਜ਼ਾਰ", "60000"),     # Punjabi
        ("1.2 ਲੱਖ ਦੀ ਬਾਈਕ", "1.2 ਲੱਖ", "120000"),
        ("ମୋତେ 60 ହଜାର ଟଙ୍କାର ଲାପଟପ ଦରକାର", "60 ହଜାର", "60000"),         # Odia
        ("1.2 ଲକ୍ଷ ଟଙ୍କାର ବାଇକ", "1.2 ଲକ୍ଷ", "120000"),
        ("mujhe 60 hazar ka laptop chahiye", "60 hazar", "60000"),       # romanised
        ("60 hazaar ka laptop", "60 hazaar", "60000"),
        ("60 hajar ka laptop", "60 hajar", "60000"),
        ("1.2 lakh ki bike", "1.2 lakh", "120000"),
        ("1 lac ki bike", "1 lac", "100000"),
        ("2 karod ka flat", "2 karod", "20000000"),
    ],
)
def test_thousand_and_lakh_in_indian_languages(text, pointer, target):
    facts = price(text, pointer)
    assert facts.problem is None, facts.problem
    assert facts.target == D(target)


@pytest.mark.parametrize(
    "text, values",
    [
        ("₹1,20,000 and 60k", ["120000", "60000"]),
        ("16% for 12 months", []),
        ("in 2027", []),
        ("RTX 4060", []),
    ],
)
def test_parse_money(text, values):
    assert [str(m.value) for m in parse_money(text)] == values
