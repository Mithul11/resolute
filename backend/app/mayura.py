"""Mayura: the finished summary in the goal's language (SRS G14).

Sarvam docs (read 25 Dec 2026): POST /translate with input, source_language_code,
target_language_code, model, mode, numerals_format. mayura:v1 takes at most 1,000
characters, sarvam-translate:v1 at most 2,000 (formal mode only). Both cover the
11 languages in LANGUAGES. The reply has `translated_text`.

The text is translated while it still has {placeholders} for every number. Code
then checks that each of them is still there, the same number of times (once, in
practice), with no new ones and no digits added. Only then are the numbers filled
in. If mayura:v1 fails that check, sarvam-translate:v1 gets one try with the same
check (live on 25 Dec 2026, mayura:v1 dropped {emi_tenure} and {emi_total_paid} from
a long Malayalam EMI sentence 3 times in 3; sarvam-translate:v1 kept them). A failed
call is not retried. Otherwise the caller shows the English summary.

A value with no digit in it, such as "fits within" in {emi_fits}, is only words:
code puts it in before translating, so it is translated with its sentence. Tested
live on 25 Dec 2026: kept as a placeholder, Mayura rewrote {emi_fits} as prose in
both Hindi and Tamil, so every translation fell back to English.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.narrate import PLACEHOLDER
from app.sarvam import SarvamError

LANGUAGES = frozenset({"bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN",
                       "pa-IN", "ta-IN", "te-IN"})
LIMITS = (("mayura:v1", 1000), ("sarvam-translate:v1", 2000))


def check_translation(source: str, translated: str) -> str | None:
    """None if the translation kept every placeholder and added no digit; else the reason."""
    want, got = Counter(PLACEHOLDER.findall(source)), Counter(PLACEHOLDER.findall(translated))
    missing = sorted(n for n in want if got[n] < want[n])
    if missing:
        return f"the translation lost placeholders: {', '.join(missing)}"
    extra = sorted(n for n in got if got[n] > want[n])
    if extra:
        return f"the translation repeated or added placeholders: {', '.join(extra)}"
    rest = PLACEHOLDER.sub("", translated)
    if any(c.isdigit() for c in rest):
        return "the translation added digits"
    if "{" in rest or "}" in rest:
        return "the translation broke a placeholder"
    if not rest.strip():
        return "the translation was empty"
    return None


async def translate_summary(client: Any, text: str, values: dict[str, str],
                            language: str) -> tuple[str | None, str | None]:
    """(filled translation, None) or (None, why the English summary is shown instead).

    `text` is the English summary with its {placeholders}, already checked by narrate.fill.
    """
    if language not in LANGUAGES:
        return None, f"translation into {language} is not supported"
    words = {k: v for k, v in values.items() if not any(c.isdigit() for c in v)}
    text = PLACEHOLDER.sub(lambda m: words.get(m.group(1), m.group(0)), text)
    models = [model for model, limit in LIMITS if len(text) <= limit]
    if not models:
        return None, f"the summary is {len(text)} characters, over the translation limit"
    problems = []
    for model in models:  # mayura:v1 first; sarvam-translate:v1 once if its check fails
        try:
            body = await client.post("/translate", {
                "input": text, "source_language_code": "en-IN", "target_language_code": language,
                "model": model, "mode": "formal", "numerals_format": "international"})
        except SarvamError as exc:
            return None, f"the translation call failed: {exc}"
        translated = body.get("translated_text") or ""
        problem = check_translation(text, translated)
        if problem is None:
            break
        problems.append(f"{model}: {problem}")
    else:
        return None, "; ".join(problems)
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], translated), None
