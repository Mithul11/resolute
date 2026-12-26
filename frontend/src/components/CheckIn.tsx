import { useRef, useState } from "react";
import { api, ApiError, type PlanStep, type SmallStep } from "../api";
import { type Recording, startRecording } from "../recorder";
import checkinSample from "../samples/checkin.json";

// Done moves on (code only). Stuck asks for one smaller step of 5 minutes or less.
export function CheckIn(props: {
  task: string;
  steps: PlanStep[];
  current: number;
  sample: boolean;
  onCurrent: (n: number | null) => void; // null: every step is done
  onUse: (product: string) => void;
}) {
  const step = props.steps.find((s) => s.n === props.current)!;
  const [small, setSmall] = useState<{ step: SmallStep; how: string; recordedFor?: string } | null>(null);
  const [stuck, setStuck] = useState(false);
  const [reason, setReason] = useState("");
  const [heard, setHeard] = useState(false);
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState<"done" | "stuck" | "hear" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recording | null>(null);

  async function done() {
    setError(null);
    if (small) { setSmall(null); return; } // the smaller step is done; back to this step
    if (props.sample) {
      const next = props.steps.find((s) => s.n === props.current + 1);
      props.onCurrent(next ? next.n : null);
      return;
    }
    setBusy("done");
    try {
      const r = await api.checkin(props.task, props.steps, props.current, "done");
      if (r.status === "done") props.onCurrent(r.all_done || !r.next ? null : r.next.n);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't go through. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function smaller() {
    setError(null);
    if (props.sample) {
      const recorded = checkinSample.stuck;
      setSmall({ step: recorded.response.step as SmallStep, how: recorded.response.how,
        recordedFor: recorded.request.steps[recorded.request.current - 1].text });
      setStuck(false);
      return;
    }
    setBusy("stuck");
    try {
      const r = await api.checkin(props.task, props.steps, props.current, "stuck", reason.trim());
      if (r.status === "stuck") {
        setSmall({ step: r.step, how: r.how });
        props.onUse("Sarvam-105B");
        setStuck(false);
        setReason("");
        setHeard(false);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't go through. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function toggleMic() {
    setError(null);
    if (recording) {
      const r = rec.current;
      rec.current = null;
      setRecording(false);
      if (!r) return;
      setBusy("hear");
      try {
        const result = await api.hear(await r.stop());
        setReason(result.heard);
        setHeard(true);
        props.onUse("Saaras");
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "That recording didn't work. Type it instead.");
      } finally {
        setBusy(null);
      }
      return;
    }
    try {
      rec.current = await startRecording(() => undefined, () => void toggleMic());
      setRecording(true);
    } catch {
      setError("Resolute needs your microphone to hear you. Allow it, or type instead.");
    }
  }

  return (
    <section aria-labelledby="now-title" aria-live="polite" className="rounded-2xl border-2 border-highlight bg-card p-5 sm:p-7">
      <h2 id="now-title" className="text-2xl font-bold">{small ? "Try this first" : `Step ${step.n} now`}</h2>
      {small ? (
        <>
          <p className="mt-2 text-xl">{small.step.text}</p>
          <p className="mt-1 text-text-secondary">
            {small.step.minutes} minutes.{" "}
            {small.how === "template" ? "A simple fixed step, because the model's ones didn't pass code's checks." : "Code checked it: 5 minutes or less, and kind."}
          </p>
          {small.recordedFor && (
            <p className="mt-1 text-sm text-text-secondary">Recorded for a different step: <q>{small.recordedFor}</q></p>
          )}
        </>
      ) : (
        <p className="mt-2 text-xl">{step.text}</p>
      )}

      {!stuck && (
        <div className="mt-5 flex flex-wrap gap-3">
          <button type="button" onClick={() => void done()} disabled={busy !== null}
            className="min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50">
            {busy === "done" ? "Saving…" : "Done"}
          </button>
          {!small && (
            <button type="button" onClick={() => setStuck(true)} disabled={busy !== null}
              className="min-h-12 rounded-full border-2 border-text px-6 font-heading text-lg font-bold disabled:opacity-50">
              I'm stuck
            </button>
          )}
        </div>
      )}

      {stuck && (
        <form className="mt-5" onSubmit={(e) => { e.preventDefault(); void smaller(); }}>
          <label htmlFor="stuck-reason" className="font-heading text-lg font-bold">What's in the way? (optional)</label>
          <textarea id="stuck-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} rows={2}
            placeholder="I don't know how to begin."
            className="mt-2 block w-full resize-none rounded-xl border border-card-border bg-page/50 p-3 text-text placeholder:text-text-secondary/70" />
          {heard && <p className="mt-1 text-sm text-text-secondary">This is what we heard. Fix it if it's wrong before you send it.</p>}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button type="submit" disabled={busy !== null || recording}
              className="min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50">
              {busy === "stuck" ? "Finding a smaller step…" : "Give me a smaller step"}
            </button>
            {!props.sample && (
              <button type="button" onClick={() => void toggleMic()} disabled={busy !== null} aria-pressed={recording}
                className="min-h-12 rounded-full border-2 border-text px-5 font-heading font-bold disabled:opacity-50">
                {recording ? "Stop and write it down" : busy === "hear" ? "Listening…" : "Say it instead"}
              </button>
            )}
            <button type="button" onClick={() => { rec.current?.cancel(); rec.current = null; setRecording(false); setStuck(false); }}
              className="underline underline-offset-4">Cancel</button>
          </div>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-failed p-3">
          <span className="font-bold text-failed">Couldn't do that. </span>{error}
        </p>
      )}
    </section>
  );
}
