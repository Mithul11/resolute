import { useRef, useState } from "react";
import { api, ApiError, type Features, type MindResult } from "../api";
import { MAX_SECONDS, type Recording, startRecording } from "../recorder";
import { LANGUAGES, type Run } from "../run";

type Mic = "idle" | "recording" | "sending";

export function Home(props: {
  features: Features | null;
  featuresError: string | null;
  language: string;
  onLanguage: (code: string) => void;
  onRun: (run: Run) => void;
  onTrySample: () => void;
  onMoney: () => void;
}) {
  const on = (name: string) => props.features?.features[name] === true;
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
    <div className="flex min-h-dvh flex-col" style={{ background: "var(--hero-blend)" }}>
      <header className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 pt-[clamp(0.75rem,2.5dvh,1.25rem)] sm:px-8">
        <span className="font-heading text-2xl font-extrabold">Resolute</span>
        <label className="flex items-center gap-2 text-sm text-text-secondary">
          Language
          <select
            value={props.language}
            onChange={(e) => props.onLanguage(e.target.value)}
            className="min-h-10 rounded-lg border border-card-border bg-card px-2 text-text"
          >
            {LANGUAGES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </label>
      </header>

      <main id="main" tabIndex={-1} className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center px-5 py-[clamp(0.75rem,3dvh,3rem)] outline-none sm:px-8">
        <div className="grid grid-cols-[1fr_auto] items-center gap-[clamp(0.75rem,3vw,2rem)]">
          <h1 className="text-[clamp(1.75rem,min(1rem+6vw,9dvh),6rem)] font-extrabold leading-[0.95] tracking-tight">
            What's on your mind?
          </h1>
          {on("speak") && (
            <div className="flex flex-col items-center gap-2">
              <button
                type="button"
                onClick={toggleMic}
                disabled={mic === "sending" || busy !== null}
                aria-pressed={mic === "recording"}
                aria-describedby="mic-status"
                className="grid size-[clamp(4rem,min(3rem+9vw,17dvh),10rem)] place-items-center rounded-full bg-primary text-on-primary shadow-[0_0_0_0.5rem_color-mix(in_srgb,var(--color-primary)_22%,transparent)] disabled:opacity-60 motion-safe:transition-transform motion-safe:active:scale-95"
              >
                <MicIcon recording={mic === "recording"} />
                <span className="sr-only">{micLabel}</span>
              </button>
              <p id="mic-status" aria-live="polite" className="max-w-[10rem] text-center text-sm leading-snug text-text-secondary">
                {mic === "recording" ? `Recording. ${left} seconds left. Tap to send.`
                  : mic === "sending" ? "Listening to what you said…"
                  : `Tap and talk, up to ${MAX_SECONDS} s.`}
              </p>
            </div>
          )}
        </div>

        <p className="mt-[clamp(0.5rem,2.5dvh,1.5rem)] max-w-xl [@media(max-height:590px)]:hidden text-[clamp(1rem,0.9rem+0.4vw,1.125rem)] text-text-secondary">
          Say it all at once. Resolute makes a list, then a plan that starts with ten minutes.
        </p>

        {on("speak") && (
          <form
            className="mt-[clamp(0.5rem,3dvh,2rem)] max-w-2xl"
            onSubmit={(e) => { e.preventDefault(); void sendText(); }}
          >
            <label htmlFor="mind-text" className="font-heading text-[clamp(1rem,0.9rem+0.5vw,1.125rem)] font-bold">Or type it</label>
            <textarea
              id="mind-text"
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={1000}
              rows={2}
              placeholder="Report due Friday. Saving for a laptop."
              className="mt-2 block h-[clamp(2.75rem,10dvh,7rem)] w-full resize-none rounded-xl border border-card-border bg-card p-3 text-text placeholder:text-text-secondary/70"
            />
            <button
              type="submit"
              disabled={busy !== null || mic !== "idle"}
              className="mt-[clamp(0.5rem,1.5dvh,0.75rem)] min-h-11 rounded-full border-2 border-text px-6 font-heading text-lg font-bold disabled:opacity-50"
            >
              {busy === "text" ? "Making your list…" : "Make my list"}
            </button>
          </form>
        )}

        {error && (
          <p role="alert" className="mt-5 max-w-2xl rounded-xl border border-failed bg-card p-3">
            <span className="font-bold text-failed">Couldn't do that. </span>{error}
          </p>
        )}
        {props.featuresError && (
          <p role="alert" className="mt-5 max-w-2xl rounded-xl border border-failed bg-card p-3">
            {props.featuresError} You can still look around with the sample data.
          </p>
        )}

        <div className="mt-[clamp(0.5rem,2.5dvh,2rem)] flex flex-wrap items-center gap-x-6 gap-y-2">
          {on("task_sheet") && (
            <>
              <input
                ref={sheetInput}
                id="sheet"
                type="file"
                accept="application/pdf,image/jpeg,image/png"
                disabled={busy !== null}
                className="peer sr-only"
                onChange={(e) => void sendSheet(e.target.files?.[0])}
              />
              <label
                htmlFor="sheet"
                className="cursor-pointer rounded-md underline decoration-highlight decoration-2 underline-offset-4 peer-focus-visible:outline-3 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-highlight"
              >
                {busy === "sheet" ? "Reading your task sheet…" : "Add a task sheet"}
              </label>
            </>
          )}
          {on("money") && (
            <button type="button" onClick={props.onMoney} className="underline decoration-highlight decoration-2 underline-offset-4">
              Save for something
            </button>
          )}
          <button type="button" onClick={props.onTrySample} className="underline decoration-2 underline-offset-4">
            Try with sample data
          </button>
        </div>

        {props.features && (
          <p className="mt-[clamp(0.5rem,3dvh,2.5rem)] max-w-2xl border-t border-card-border pt-[clamp(0.5rem,1.5dvh,1rem)] text-xs leading-snug text-text-secondary sm:text-sm">
            {props.features.notes_privacy} Task sheets are sent to Sarvam as uploaded, so
            never add a bank statement there.
          </p>
        )}
      </main>
    </div>
  );
}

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
