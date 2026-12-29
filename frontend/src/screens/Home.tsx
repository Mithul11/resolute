import { useRef, useState } from "react";
import { api, ApiError, type Features, type MindResult } from "../api";
import { MAX_SECONDS, type Recording, startRecording } from "../recorder";
import type { Run } from "../run";
import { RecordedRun } from "../components/RecordedRun";
import { Problem } from "../components/Shell";
import { useWaking } from "../waking";

type Mic = "idle" | "recording" | "sending";

export function Home(props: {
  features: Features | null;
  featuresError: string | null;
  resume: string | null; // the task of a plan already under way
  onResume: () => void;
  onRun: (run: Run) => void;
  onTrySample: () => void;
  onMoney: () => void;
}) {
  // While the server is waking, the note box is already there: sending a note waits for it.
  const on = (name: string) => (props.features ? props.features.features[name] === true : name === "speak" && !props.featuresError);
  const waking = useWaking();
  const [mic, setMic] = useState<Mic>("idle");
  const [seconds, setSeconds] = useState(0);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"text" | "sheet" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const recording = useRef<Recording | null>(null);
  const sheetInput = useRef<HTMLInputElement>(null);

  // A list from speech or text is sorted straight away; both go to the confirm card.
  async function finish(mind: MindResult, used: string[]) {
    const context = mind.heard ?? text;
    if (on("sort") && mind.items.length > 0) {
      try {
        const sort = await api.sort(mind.items, context);
        props.onRun({ mind, sort, context, used: [...used, "Prism"] });
        return;
      } catch {
        // Sorting is a help, not a must: the person sorts the items on the next screen.
      }
    }
    props.onRun({ mind, context, used });
  }

  async function toggleMic() {
    setError(null);
    if (mic === "recording") return stopAndSend();
    try {
      recording.current = await startRecording(setSeconds, () => void stopAndSend());
      setSeconds(0);
      setMic("recording");
    } catch {
      setError("Resolute needs your microphone to hear you. Allow it in your browser, or type instead.");
    }
  }

  async function stopAndSend() {
    const r = recording.current;
    if (!r) return;
    recording.current = null;
    setMic("sending");
    try {
      const wav = await r.stop();
      await finish(await api.mindFromVoice(wav), ["Dictate"]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That recording didn't work. Try again, or type it.");
      setMic("idle");
    }
  }

  async function sendText() {
    if (!text.trim()) return setError("Write what's on your mind first, or use the microphone.");
    setError(null);
    setBusy("text");
    try {
      await finish(await api.mindFromText(text.trim()), ["Sarvam-105B"]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't work. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function sendSheet(file: File | undefined) {
    if (!file) return;
    setError(null);
    setBusy("sheet");
    try {
      const sheet = await api.taskSheet(file);
      props.onRun({ sheet, used: ["Document AI"] });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The sheet couldn't be read. Try again, or type the task.");
    } finally {
      setBusy(null);
      if (sheetInput.current) sheetInput.current.value = "";
    }
  }

  const left = Math.max(0, Math.ceil(MAX_SECONDS - seconds));
  const micLabel = mic === "recording" ? "Stop and send" : mic === "sending" ? "Listening…" : "Speak";

  return (
    <main id="main" tabIndex={-1} className="bg-dawn flex flex-1 outline-none">
    <div className="mx-auto flex w-full max-w-[92rem] flex-col justify-center gap-[clamp(0.5rem,2.4dvh,2rem)] px-4 py-[clamp(0.5rem,2dvh,2rem)] sm:px-8">
      <section aria-labelledby="ask" className="grid gap-10 py-[clamp(0.25rem,2dvh,2rem)] tall:lg:grid-cols-[1.1fr_1fr]">
        <div className="grid grid-cols-[1fr_auto] items-center gap-x-4 self-center sm:gap-x-8 tall:lg:grid-cols-1">
          <div>
            <h1 id="ask" className="text-[clamp(1.75rem,min(1rem+5vw,9dvh),5.25rem)] font-extrabold leading-[0.95] tracking-tight">
              What's on your mind?
            </h1>
            {props.resume ? (
              <p className="mt-[clamp(0.25rem,2dvh,1.25rem)] max-w-xl text-lg text-on-dawn-soft">
                You're part way through{" "}
                <button type="button" onClick={props.onResume} className="min-h-6 text-left font-bold text-on-dawn underline underline-offset-4">
                  {props.resume}
                </button>
              </p>
            ) : (
              <p className="mt-[clamp(0.25rem,2dvh,1.25rem)] max-w-xl text-[clamp(1rem,0.9rem+0.4vw,1.25rem)] leading-snug text-on-dawn-soft max-sm:[@media(max-height:700px)]:hidden">
                Say it all at once. Resolute makes a list, then a plan that starts with ten minutes.
              </p>
            )}
          </div>
          {on("speak") && (
            <div className="flex flex-col items-center gap-2 tall:lg:mt-[clamp(0.5rem,3dvh,2.25rem)] tall:lg:flex-row tall:lg:gap-5">
              <button
                type="button"
                onClick={toggleMic}
                disabled={mic === "sending" || busy !== null}
                aria-pressed={mic === "recording"}
                aria-describedby="mic-status"
                className={`grid size-[clamp(4rem,min(3rem+7vw,14dvh),7rem)] shrink-0 place-items-center rounded-full bg-primary text-on-primary ring-8 ring-on-dawn/20 hover:ring-on-dawn/35 disabled:opacity-60 motion-safe:transition motion-safe:active:scale-95 ${mic === "recording" ? "ring-on-dawn/60" : ""}`}
              >
                <MicIcon recording={mic === "recording"} />
                <span className="sr-only">{micLabel}</span>
              </button>
              <p id="mic-status" aria-live="polite" className="max-w-[8rem] text-center text-sm leading-snug tall:lg:max-w-none tall:lg:text-left tall:lg:text-lg">
                {mic === "recording" ? `Recording. ${left} seconds left. Tap to send.`
                  : mic === "sending" ? (waking ? "Waiting for the server to start…" : "Listening to what you said…")
                  : `Tap and talk, up to ${MAX_SECONDS} seconds.`}
              </p>
            </div>
          )}
        </div>
        <RecordedRun />
      </section>

      {on("speak") && (
        <form onSubmit={(e) => { e.preventDefault(); void sendText(); }}
          className="card grid gap-2 p-3 text-text sm:grid-cols-[1fr_auto] sm:items-center sm:gap-4 sm:p-4">
          <label htmlFor="mind-text" className="sr-only">Or type it</label>
          <textarea
            id="mind-text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void sendText(); } }}
            maxLength={1000}
            rows={2}
            placeholder="Or type it: report due Friday, saving for a laptop"
            className="field block h-[clamp(3.25rem,9dvh,5rem)] resize-none leading-snug max-sm:text-base"
          />
          <button type="submit" disabled={busy !== null || mic !== "idle"} className="btn btn-outline">
            {busy === "text" ? "Making your list…" : "Make my list"}
          </button>
          {props.features && (
            <p className="text-xs leading-snug text-text-secondary sm:col-span-2 sm:text-sm">
              {props.features.notes_privacy} Task sheets are sent to Sarvam as uploaded, so
              never add a bank statement there.
            </p>
          )}
        </form>
      )}

      {error && <div className="text-text"><Problem>{error}</Problem></div>}
      {props.featuresError && <div className="text-text"><Problem>{props.featuresError} Try the sample data below.</Problem></div>}

      <div className="grid auto-cols-fr grid-flow-col gap-2 sm:gap-4">
        {on("task_sheet") && (
          <div className="relative">
            <input
              ref={sheetInput}
              id="sheet"
              type="file"
              accept="application/pdf,image/jpeg,image/png"
              disabled={busy !== null}
              className="peer sr-only"
              onChange={(e) => void sendSheet(e.target.files?.[0])}
            />
            <label htmlFor="sheet" className={`${WAY} peer-focus-visible:outline-3 peer-focus-visible:outline-offset-3 peer-focus-visible:outline-highlight`}>
              <span className="font-bold">{busy === "sheet" ? "Reading your task sheet…" : "Add a task sheet"}</span>
              <span className={HINT}>A photo or PDF becomes a plan</span>
            </label>
          </div>
        )}
        {on("money") && (
          <button type="button" onClick={props.onMoney} className={WAY}>
            <span className="font-bold">Save for something</span>
            <span className={HINT}>See when you can afford it</span>
          </button>
        )}
        <button type="button" onClick={props.onTrySample} className={WAY}>
          <span className="font-bold">Try with sample data</span>
          <span className={HINT}>A recorded run, no typing</span>
        </button>
      </div>

    </div>
    </main>
  );
}

const WAY = "card text-text flex h-full min-h-12 w-full cursor-pointer flex-col justify-center px-3 py-2 text-left text-sm leading-tight hover:border-highlight hover:text-highlight sm:px-5 sm:text-lg";
const HINT = "hidden text-base text-text-secondary sm:block [@media(max-height:620px)]:hidden";

function MicIcon({ recording }: { recording: boolean }) {
  if (recording) {
    return <svg aria-hidden="true" viewBox="0 0 24 24" className="size-[38%]"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" /></svg>;
  }
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="size-[45%]" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}
