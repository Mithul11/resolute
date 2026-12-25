"""Check all 10 Indian languages live: voice goal -> intake -> summary -> speech.

Run from backend/:  uv run python scripts/languages_live.py [--out DIR] [codes...]
For each language: Bulbul says a goal sentence (WAV, 16 kHz), Saaras hears it, the
intake step reads the goal and code reads the price, then the summary is made from
the sample statement: Hindi and Tamil from the fixed sentences, the other eight by
the model in English, then Mayura (shown as machine translated). Bulbul then reads
the summary; with --out the MP3s are saved there. About 5 Sarvam calls per language.
Prints no key.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import sys
from decimal import Decimal
from pathlib import Path

from app import prompts
from app.agent_models import GoalIntake
from app.amounts import extract_facts
from app.bulbul import speak
from app.config import load_settings
from app.finance import FuturesInput, analyze_spending, compare_futures
from app.localize import FIXED_SENTENCES, INDIAN, NAMES, fixed_summary, normalise
from app.mayura import translate_summary
from app.narrate import summary_values
from app.saaras import transcribe
from app.sarvam import SarvamClient, SarvamError
from app.statement import read_statement
from app.summary import write_summary

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "statement.csv"
GOALS = {  # a ₹60,000 laptop, as in tests/test_amounts.py
    "hi-IN": "मुझे 60 हज़ार का लैपटॉप चाहिए",
    "bn-IN": "আমি ৬০ হাজার টাকার ল্যাপটপ চাই",
    "gu-IN": "મારે 60 હજાર રૂપિયાનું લેપટોપ જોઈએ",
    "kn-IN": "ನನಗೆ 60 ಸಾವಿರ ರೂಪಾಯಿ ಲ್ಯಾಪ್‌ಟಾಪ್ ಬೇಕು",
    "ml-IN": "എനിക്ക് 60 ആയിരം രൂപയുടെ ലാപ്ടോപ്പ് വേണം",
    "mr-IN": "मला 60 हजार रुपयांचा लॅपटॉप हवा",
    "od-IN": "ମୋତେ 60 ହଜାର ଟଙ୍କାର ଲାପଟପ ଦରକାର",
    "pa-IN": "ਮੈਨੂੰ 60 ਹਜ਼ਾਰ ਰੁਪਏ ਦਾ ਲੈਪਟਾਪ ਚਾਹੀਦਾ",
    "ta-IN": "எனக்கு 60 ஆயிரம் ரூபாய் லேப்டாப் வேண்டும்",
    "te-IN": "నాకు 60 వేల రూపాయల ల్యాప్‌టాప్ కావాలి",
}


def sample_parts() -> tuple[dict, dict, dict]:
    summary = analyze_spending(read_statement(SAMPLE.read_bytes()))
    inp = FuturesInput(monthly_surplus=summary.monthly_surplus,
                       monthly_by_category=summary.monthly_by_category, price=Decimal("60000"),
                       cuts={"Food delivery": Decimal("2500")},
                       unused_subscriptions=summary.recurring_subscriptions)
    futures = compare_futures(inp)
    return summary.model_dump(mode="json"), futures.model_dump(mode="json"), inp.model_dump(mode="json")


async def goal_audio(llm: SarvamClient, text: str, language: str) -> bytes:
    body = await llm.post("/text-to-speech", {
        "text": text, "language_code": language, "model": "bulbul:v3", "speaker": "priya",
        "output_audio_codec": "wav", "speech_sample_rate": 16000})
    return base64.b64decode(body["audios"][0])


async def summary_for(llm: SarvamClient, language: str, parts: tuple[dict, dict, dict]) -> tuple[str, str, bool]:
    """(text, how it was made, whether it is in `language`)."""
    if language in FIXED_SENTENCES:
        return fixed_summary(language, *parts), "fixed sentences", True
    values = summary_values(*parts)
    result = await write_summary(llm, values, "en-IN")
    translated, problem = await translate_summary(llm, result.raw, values, language)
    if translated is None:
        return result.text, f"English shown: {problem}", False
    return translated, f"machine translated, English written {result.outcome}", True


async def check(llm: SarvamClient, language: str, parts: tuple[dict, dict, dict], out: Path | None) -> bool:
    print(f"\n=== {NAMES[language]} ({language}) ===\nsaid:    {GOALS[language]}")
    heard = await transcribe(llm, await goal_audio(llm, GOALS[language], language), "goal.wav")
    print(f"heard:   {heard.text}  [{heard.language_code}, {heard.seconds:.1f} s]")
    goal = await llm.chat_json(prompts.intake_messages(heard.text), GoalIntake, max_tokens=1500)
    facts = extract_facts(heard.text, price_text=goal.price_text, saved_text=goal.saved_text)
    wanted = normalise(goal.language)
    price_ok = facts.target == Decimal("60000")
    print(f"intake:  language {goal.language} -> {wanted}; price {facts.target} "
          f"({'ok' if price_ok else 'WRONG'}, read from {goal.price_text!r})")
    text, how, in_language = await summary_for(llm, wanted, parts)
    print(f"summary: [{how}]\n  {text}")
    audio = await speak(llm, text, wanted if in_language else "en-IN")
    print(f"speech:  {len(audio):,} bytes of MP3")
    if out:
        (out / f"summary-{language}.mp3").write_bytes(audio)
    return price_ok and heard.language_code == language and wanted == language and in_language


async def main(codes: list[str], out: Path | None) -> int:
    parts = sample_parts()
    passed: list[str] = []
    async with SarvamClient(load_settings()) as llm:
        for language in codes:
            try:
                if await check(llm, language, parts, out):
                    passed.append(language)
            except SarvamError as exc:
                print(f"Sarvam call failed: {exc}")
    print(f"\n{len(passed)} of {len(codes)} languages fully worked: {', '.join(passed) or 'none'}")
    return 0 if len(passed) == len(codes) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="folder for the summary MP3s")
    parser.add_argument("codes", nargs="*", default=sorted(INDIAN))
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    sys.exit(asyncio.run(main(args.codes, args.out)))
