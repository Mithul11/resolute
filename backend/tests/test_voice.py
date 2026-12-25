"""Saaras (voice to text), Mayura (translate the summary), Bulbul (read it aloud).

Fakes only: no request leaves the machine. Each failure must leave a text result.
"""

from __future__ import annotations

import asyncio
import base64
import io
import struct
import wave

import pytest

from app import cli
from app.bulbul import MAX_CHARS, SpeechError, fit, speak
from app.localize import MACHINE_LABEL
from app.mayura import check_translation, translate_summary
from app.saaras import MAX_SECONDS, VoiceError, audio_seconds, check_recording, transcribe
from app.sarvam import SarvamError
from tests.test_graph import GOAL, GOOD_PLAN, SUMMARY, FakeSarvam, run_goal


def wav(seconds: float, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(seconds * rate))
    return buf.getvalue()


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", 8 + len(body)) + kind + body


def m4a(seconds: float, version: int = 0) -> bytes:
    scale = 1000
    if version == 1:
        mvhd = bytes([1, 0, 0, 0]) + b"\0" * 16 + struct.pack(">IQ", scale, int(seconds * scale))
    else:
        mvhd = bytes([0, 0, 0, 0]) + b"\0" * 8 + struct.pack(">II", scale, int(seconds * scale))
    return box(b"ftyp", b"M4A \0\0\0\0") + box(b"moov", box(b"mvhd", mvhd + b"\0" * 80))


def run(coro):
    return asyncio.run(coro)


async def with_client(fake: FakeSarvam, fn):
    async with fake.client() as client:
        return await fn(client)


def sent(fake: FakeSarvam, i: int = 0) -> str:
    """The i-th request body to a non-chat endpoint, as text."""
    return fake.bodies[i].decode("utf-8", errors="replace")


@pytest.fixture(autouse=True)
def keep_bodies(monkeypatch):
    """Record whole request bodies, so tests can read multipart and JSON fields."""
    original = FakeSarvam.handler

    def handler(self, request):
        if request.url.path != "/v2/chat/completions":
            self.bodies = getattr(self, "bodies", []) + [request.content]
        return original(self, request)
    monkeypatch.setattr(FakeSarvam, "handler", handler)


# ---------- Saaras: the 28-second limit is measured by code ----------

@pytest.mark.parametrize("data, seconds", [
    (wav(3), 3.0), (wav(27.5), 27.5), (m4a(4.2), 4.2), (m4a(12, version=1), 12.0)])
def test_code_measures_the_recording(data, seconds):
    assert audio_seconds(data) == pytest.approx(seconds)


@pytest.mark.parametrize("data", [wav(29), m4a(28.5), m4a(120, version=1)])
def test_recordings_over_28_seconds_are_refused(data):
    assert MAX_SECONDS == 28
    with pytest.raises(VoiceError, match="limit is 28 seconds"):
        check_recording(data)


@pytest.mark.parametrize("data, match", [
    (b"", "empty"), (b"OggS" + b"\0" * 60, "WAV or M4A"), (b"\x1aE\xdf\xa3webm", "WAV or M4A"),
    (box(b"ftyp", b"M4A \0\0\0\0") + box(b"free", b""), "no length"), (wav(0), "no sound")])
def test_unusable_recordings_are_refused(data, match):
    with pytest.raises(VoiceError, match=match):
        check_recording(data)


def test_a_long_recording_is_refused_before_any_request():
    fake = FakeSarvam()
    with pytest.raises(VoiceError):
        run(with_client(fake, lambda c: transcribe(c, wav(30), "goal.wav")))
    assert fake.requests == []


def test_transcribe_sends_the_documented_fields():
    fake = FakeSarvam(**{"/speech-to-text": [
        {"request_id": "r1", "transcript": " मुझे 60 हज़ार का लैपटॉप चाहिए ", "language_code": "hi-IN"}]})
    heard = run(with_client(fake, lambda c: transcribe(c, wav(3), "goal.wav")))
    assert (heard.text, heard.language_code, heard.seconds) == ("मुझे 60 हज़ार का लैपटॉप चाहिए", "hi-IN", 3.0)
    body = sent(fake)
    for field, value in (("model", "saaras:v4"), ("mode", "transcribe"), ("language_code", "unknown")):
        assert f'name="{field}"\r\n\r\n{value}\r\n' in body
    assert 'name="file"; filename="goal.wav"' in body
    assert fake.names() == ["/speech-to-text"]


def test_silence_is_not_a_goal():
    fake = FakeSarvam(**{"/speech-to-text": [{"transcript": "  ", "language_code": None}]})
    with pytest.raises(VoiceError, match="No words"):
        run(with_client(fake, lambda c: transcribe(c, wav(2), "goal.wav")))


# ---------- Mayura: placeholders checked before any number goes in ----------

SOURCE = "You keep {monthly_surplus} a month. It takes {change_nothing_time}."
VALUES = {"monthly_surplus": "₹6,000", "change_nothing_time": "10 months"}
HINDI = "आप हर महीने {monthly_surplus} बचाते हैं। इसमें {change_nothing_time} लगते हैं।"


def test_a_faithful_translation_passes():
    assert check_translation(SOURCE, HINDI) is None


@pytest.mark.parametrize("translated, reason", [
    ("आप हर महीने बचाते हैं। इसमें {change_nothing_time} लगते हैं।", "lost placeholders: monthly_surplus"),
    ("आप {monthly_surplus} {monthly_surplus} बचाते हैं। {change_nothing_time}", "repeated or added"),
    ("आप {monthly_surplus} बचाते हैं। {change_nothing_time} {price}", "repeated or added placeholders: price"),
    ("आप {मासिक_बचत} बचाते हैं। {change_nothing_time}", "lost placeholders: monthly_surplus"),
    ("आप 6000 यानी {monthly_surplus} बचाते हैं। {change_nothing_time}", "added digits"),
    ("आप ६ हज़ार यानी {monthly_surplus} बचाते हैं। {change_nothing_time}", "added digits"),
    ("आप {monthly_surplus} बचाते हैं। {change_nothing_time} {", "broke a placeholder"),
])
def test_a_changed_translation_is_rejected(translated, reason):
    assert reason in check_translation(SOURCE, translated)


def test_translate_fills_numbers_only_after_the_check():
    fake = FakeSarvam(**{"/translate": [{"translated_text": HINDI, "source_language_code": "en-IN"}]})
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "hi-IN")))
    assert problem is None
    assert text == "आप हर महीने ₹6,000 बचाते हैं। इसमें 10 months लगते हैं।"
    import json
    assert json.loads(sent(fake)) == {
        "input": SOURCE, "source_language_code": "en-IN", "target_language_code": "hi-IN",
        "model": "mayura:v1", "mode": "formal", "numerals_format": "international"}


def test_long_summaries_use_sarvam_translate_and_too_long_ones_stay_english():
    long = SOURCE + " Spend less." * 100  # over 1,000 characters
    fake = FakeSarvam(**{"/translate": [{"translated_text": HINDI + " कम खर्च करें।"}]})
    text, _ = run(with_client(fake, lambda c: translate_summary(c, long, VALUES, "hi-IN")))
    assert text and '"model":"sarvam-translate:v1"' in sent(fake)
    text, problem = run(with_client(FakeSarvam(), lambda c: translate_summary(
        c, SOURCE + " x" * 1100, VALUES, "hi-IN")))
    assert text is None and "over the translation limit" in problem


@pytest.mark.parametrize("script, reason", [
    ([400], "translation call failed"), ([503, 503, 503], "translation call failed"),
    ([{"translated_text": ""}] * 2, "lost placeholders")])
def test_translation_failures_give_a_reason(script, reason):
    fake = FakeSarvam(**{"/translate": script})
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "hi-IN")))
    assert text is None and reason in problem


def test_a_failed_check_gets_one_try_with_sarvam_translate():
    fake = FakeSarvam(**{"/translate": [{"translated_text": "अगर आप कुछ नहीं बदलते तो समय लगता है।"},
                                        {"translated_text": HINDI}]})
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "hi-IN")))
    assert problem is None and text
    assert '"model":"mayura:v1"' in sent(fake, 0) and '"model":"sarvam-translate:v1"' in sent(fake, 1)


def test_both_models_failing_gives_both_reasons_and_no_third_call():
    fake = FakeSarvam(**{"/translate": [{"translated_text": "कुछ नहीं।"}, {"translated_text": "१२ {x}"}]})
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "hi-IN")))
    assert text is None and len(fake.requests) == 2
    assert problem.startswith("mayura:v1: the translation lost placeholders")
    assert "; sarvam-translate:v1: the translation lost placeholders" in problem


def test_a_failed_call_is_not_retried_with_the_other_model():
    fake = FakeSarvam(**{"/translate": [402]})
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "hi-IN")))
    assert text is None and "translation call failed" in problem and len(fake.requests) == 1


def test_unsupported_language_is_not_sent():
    fake = FakeSarvam()
    text, problem = run(with_client(fake, lambda c: translate_summary(c, SOURCE, VALUES, "ur-IN")))
    assert text is None and "not supported" in problem and fake.requests == []


# ---------- the summary step: translated, or English with the reason ----------
# Hindi and Tamil use fixed sentences (test_localize.py); the other eight use Mayura.

BENGALI_GOAL = {**GOAL, "title": "ল্যাপটপ কেনা", "language": "bn-IN", "price_text": "৬০ হাজার"}
BENGALI_GOAL_TEXT = "আমি ৬০ হাজার টাকার ল্যাপটপ চাই"
BENGALI_SUMMARY = ("কিছু না বদলালে, ল্যাপটপে {change_nothing_time} লাগবে। "
                   "আপনার কাটছাঁটে {cut_spending_time} লাগবে।")


def test_a_bengali_goal_gets_a_labelled_machine_translation(sample_bytes):
    fake = FakeSarvam(GoalIntake=[BENGALI_GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY],
                      **{"/translate": [{"translated_text": BENGALI_SUMMARY}]})
    runner, events, _ = run_goal(fake, BENGALI_GOAL_TEXT, sample_bytes)
    r = runner.result
    assert r["status"] == "done"
    translated, labelled = r["message"].split("\n\n")[:2]
    label, english = labelled.split("\n", 1)
    assert translated == "কিছু না বদলালে, ল্যাপটপে 10 months লাগবে। আপনার কাটছাঁটে 7 months লাগবে।"
    assert label == MACHINE_LABEL and english.startswith("If you change nothing, the laptop takes 10 months")
    s = r["summary"]
    assert s["language"] == "bn-IN" and s["machine_translated"] is True and s["text"] == translated
    assert s["english"] == english
    assert any(e["type"] == "summary_translated" for e in events)
    summary_request = next(q for q in fake.requests if '"SummaryReply"' in q)
    assert "in the language en-IN" in summary_request  # written in English, then translated
    assert '"input":"' + SUMMARY["text"] in sent(fake)  # translated with its placeholders


@pytest.mark.parametrize("replies, reason", [
    ([{"translated_text": "কিছু না বদলালে ১০ মাস লাগবে।"}] * 2, "lost placeholders"),
    ([500], "translation call failed"), ([402], "translation call failed")])
def test_a_failed_translation_shows_the_english_summary(sample_bytes, replies, reason):
    fake = FakeSarvam(GoalIntake=[BENGALI_GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY],
                      **{"/translate": replies})
    runner, events, _ = run_goal(fake, BENGALI_GOAL_TEXT, sample_bytes)
    r = runner.result
    assert r["status"] == "done"
    assert r["message"].startswith("If you change nothing, the laptop takes 10 months")
    assert MACHINE_LABEL not in r["message"]
    assert r["summary"]["language"] == "en-IN" and "machine_translated" not in r["summary"]
    recovery = [e["data"] for e in events if e["type"] == "recovery_chosen"]
    assert recovery[-1]["choice"] == "show the English summary" and reason in recovery[-1]["reason"]


def test_an_english_goal_is_not_translated(sample_bytes):
    fake = FakeSarvam(GoalIntake=[GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY])
    runner, _, _ = run_goal(fake, "I want a ₹60,000 laptop", sample_bytes)
    assert "/translate" not in fake.names() and runner.result["summary"]["language"] == "en-IN"


# ---------- Bulbul ----------

MP3 = b"ID3fake-mp3-bytes"


@pytest.mark.parametrize("audio", [base64.b64encode(MP3).decode(), {"audio": base64.b64encode(MP3).decode()}])
def test_speak_sends_the_documented_fields_and_decodes(audio):
    fake = FakeSarvam(**{"/text-to-speech": [{"request_id": "r", "audios": [audio]}]})
    data = run(with_client(fake, lambda c: speak(c, "नमस्ते। आप ₹6,000 बचाते हैं।", "hi-IN")))
    assert data == MP3
    import json
    body = json.loads(sent(fake))
    assert body == {"text": "नमस्ते। आप ₹6,000 बचाते हैं।", "language_code": "hi-IN", "model": "bulbul:v3",
                    "speaker": "priya", "output_audio_codec": "mp3"}


@pytest.mark.parametrize("body, match", [
    ({"audios": []}, "no audio"), ({"audios": ["not base64!!"]}, "not base64"), ({"audios": [""]}, "empty")])
def test_bad_audio_is_an_error(body, match):
    fake = FakeSarvam(**{"/text-to-speech": [body]})
    with pytest.raises(SpeechError, match=match):
        run(with_client(fake, lambda c: speak(c, "Hello.", "en-IN")))


def test_speak_refuses_unsupported_languages_without_a_request():
    fake = FakeSarvam()
    with pytest.raises(SpeechError, match="not supported"):
        run(with_client(fake, lambda c: speak(c, "Hello.", "ur-IN")))
    assert fake.requests == []


def test_long_text_is_cut_at_a_sentence_end():
    text = "यह एक वाक्य है। " * 300
    cut = fit(text)
    assert len(cut) <= MAX_CHARS and cut.endswith("।")
    assert fit("Short. Text.") == "Short. Text."


# ---------- CLI: confirm the transcript; failures still end with text ----------

class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    async def post(self, path, payload=None, *, files=None, data=None):
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def inputs(monkeypatch, *answers):
    queue = list(answers)

    def fake_input(prompt=""):
        if not queue:
            raise EOFError
        return queue.pop(0)
    monkeypatch.setattr("builtins.input", fake_input)


HEARD = {"transcript": "Mujhe 60 hazar ka laptop chahiye", "language_code": "hi-IN"}


def test_cli_uses_the_heard_goal_only_after_enter(monkeypatch, tmp_path, capsys):
    audio = tmp_path / "goal.wav"
    audio.write_bytes(wav(3))
    inputs(monkeypatch, "")
    assert run(cli.goal_from_voice(FakeLLM([HEARD]), audio)) == HEARD["transcript"]
    assert "I heard (hi-IN, 3 s):\n  Mujhe 60 hazar ka laptop chahiye" in capsys.readouterr().out


def test_cli_lets_you_correct_the_heard_goal(monkeypatch, tmp_path):
    audio = tmp_path / "goal.wav"
    audio.write_bytes(wav(3))
    inputs(monkeypatch, "Mujhe 70 hazar ka laptop chahiye")
    assert run(cli.goal_from_voice(FakeLLM([HEARD]), audio)) == "Mujhe 70 hazar ka laptop chahiye"


def test_cli_starts_nothing_without_confirmation(monkeypatch, tmp_path):
    audio = tmp_path / "goal.wav"
    audio.write_bytes(wav(3))
    inputs(monkeypatch)  # no one answers
    assert run(cli.goal_from_voice(FakeLLM([HEARD]), audio)) is None


@pytest.mark.parametrize("seconds", [40, 3])
def test_cli_falls_back_to_typing_when_voice_fails(monkeypatch, tmp_path, seconds, capsys):
    audio = tmp_path / "goal.wav"
    audio.write_bytes(wav(seconds))  # 40 s: refused by code; 3 s: Sarvam fails
    inputs(monkeypatch, "I want a ₹60,000 laptop")
    llm = FakeLLM([SarvamError("Sarvam returned HTTP 400")])
    assert run(cli.goal_from_voice(llm, audio)) == "I want a ₹60,000 laptop"
    assert "Couldn't use the recording" in capsys.readouterr().out


def test_cli_voice_takes_the_statement_as_its_only_positional():
    args, _ = cli.parse_args(["--voice", "goal.m4a", "statement.csv", "--speak"])
    assert (args.goal, args.statement, args.voice, args.speak) == (None, "statement.csv", "goal.m4a", True)


def test_cli_saves_the_summary_read_aloud(tmp_path):
    llm = FakeLLM([{"audios": [base64.b64encode(MP3).decode()]}])
    path = run(cli.save_speech(llm, {"summary": {"text": "Hello.", "language": "en-IN"}}, tmp_path))
    assert path.read_bytes() == MP3 and path.name == "resolute-summary.mp3"


@pytest.mark.parametrize("llm, result", [
    (FakeLLM([SarvamError("Sarvam credits are finished (402).")]), {"summary": {"text": "Hi.", "language": "en-IN"}}),
    (FakeLLM([]), {"summary": {"text": "Hi.", "language": "ur-IN"}}),
    (FakeLLM([]), {"summary": None})])
def test_cli_speech_failure_leaves_the_text_result(tmp_path, llm, result, capsys):
    assert run(cli.save_speech(llm, result, tmp_path)) is None
    assert not list(tmp_path.iterdir())
    out = capsys.readouterr().out
    assert "The text above is the full result" in out or "Nothing to read aloud" in out


# ---------- Telugu and English, end to end with fakes ----------

TELUGU_GOAL = {**GOAL, "title": "ల్యాప్‌టాప్ కొనడం", "language": "te-IN", "price_text": "60 వేల"}
TELUGU_SUMMARY = ("ఏమీ మార్చకపోతే, ల్యాప్‌టాప్‌కు {change_nothing_time} పడుతుంది. "
                  "మీ కోతలతో {cut_spending_time} పడుతుంది.")


def test_a_telugu_goal_gets_a_labelled_machine_translation(sample_bytes):
    fake = FakeSarvam(GoalIntake=[TELUGU_GOAL], PlannerReply=[GOOD_PLAN], SummaryReply=[SUMMARY],
                      **{"/translate": [{"translated_text": TELUGU_SUMMARY}]})
    runner, events, _ = run_goal(fake, "నాకు 60 వేల రూపాయల ల్యాప్‌టాప్ కావాలి", sample_bytes)
    r = runner.result
    assert r["status"] == "done"
    assert r["message"].startswith("ఏమీ మార్చకపోతే, ల్యాప్‌టాప్‌కు 10 months పడుతుంది.")
    assert MACHINE_LABEL in r["message"] and r["summary"]["language"] == "te-IN"
    assert '"target_language_code":"te-IN"' in sent(fake)


def test_a_tamil_translation_that_adds_tamil_digits_is_rejected():
    assert "added digits" in check_translation(SOURCE, "நீங்கள் ௬ ஆயிரம் {monthly_surplus} {change_nothing_time}")


@pytest.mark.parametrize("language, text", [
    ("ta-IN", "நீங்கள் மாதம் ₹6,000 சேமிக்கிறீர்கள்."), ("en-IN", "You keep ₹6,000 a month.")])
def test_speak_in_tamil_and_english(language, text):
    import json
    fake = FakeSarvam(**{"/text-to-speech": [{"audios": [base64.b64encode(MP3).decode()]}]})
    assert run(with_client(fake, lambda c: speak(c, text, language))) == MP3
    assert json.loads(sent(fake))["language_code"] == language


@pytest.mark.parametrize("heard", [
    {"transcript": "எனக்கு 60 ஆயிரம் ரூபாய் லேப்டாப் வேண்டும்", "language_code": "ta-IN"},
    {"transcript": "I want a 60,000 rupee laptop", "language_code": "en-IN"}])
def test_tamil_and_english_recordings_are_transcribed(heard):
    fake = FakeSarvam(**{"/speech-to-text": [heard]})
    result = run(with_client(fake, lambda c: transcribe(c, wav(3), "goal.wav")))
    assert (result.text, result.language_code) == (heard["transcript"], heard["language_code"])


# ---------- word-only values are translated as words; numbers stay placeholders ----------

def test_word_values_are_sent_as_words_and_numbers_as_placeholders():
    import json
    text = "You keep {monthly_surplus} a month. This EMI {emi_fits} your surplus."
    values = {"monthly_surplus": "₹6,000", "emi_fits": "fits within"}
    hindi = "आप हर महीने {monthly_surplus} बचाते हैं। यह EMI आपकी बचत के भीतर है।"
    fake = FakeSarvam(**{"/translate": [{"translated_text": hindi}]})
    out, problem = run(with_client(fake, lambda c: translate_summary(c, text, values, "hi-IN")))
    assert problem is None
    assert json.loads(sent(fake))["input"] == (
        "You keep {monthly_surplus} a month. This EMI fits within your surplus.")
    assert out == "आप हर महीने ₹6,000 बचाते हैं। यह EMI आपकी बचत के भीतर है।"


def test_a_number_placeholder_is_still_required():
    text = "You keep {monthly_surplus} a month. This EMI {emi_fits} your surplus."
    values = {"monthly_surplus": "₹6,000", "emi_fits": "fits within"}
    fake = FakeSarvam(**{"/translate": [{"translated_text": "आप हर महीने बचाते हैं। यह EMI ठीक है।"}] * 2})
    out, problem = run(with_client(fake, lambda c: translate_summary(c, text, values, "hi-IN")))
    assert out is None and "lost placeholders: monthly_surplus" in problem
