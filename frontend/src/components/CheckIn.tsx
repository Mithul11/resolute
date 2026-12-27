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
    <section aria-labelledby="now-title" aria-live="polite" className="bg-dawn rounded-2xl p-5 sm:p-6">
      <div className="flex gap-1.5" role="img" aria-label={`Step ${step.n} of ${props.steps.length}`}>
        {props.steps.map((s) => (
          <span key={s.n} className={`h-2 flex-1 rounded-full ${s.n < step.n ? "bg-on-dawn" : s.n === step.n ? "bg-primary" : "bg-on-dawn/25"}`} />
        ))}
      </div>
      <h2 id="now-title" className="mt-4 text-lg font-bold text-on-dawn-soft">{small ? "Try this first" : `Step ${step.n} of ${props.steps.length}, ${step.minutes} minutes`}</h2>
      {small ? (
        <>
          <p className="mt-2 font-heading text-2xl font-bold leading-tight">{small.step.text}</p>
          <p className="mt-2 text-on-dawn-soft">
            {small.step.minutes} minutes.{" "}
            {small.how === "template" ? "A simple fixed step, because the model's ones didn't pass code's checks." : "Code checked it: 5 minutes or less, and kind."}
          </p>
          {small.recordedFor && (
            <p className="mt-1 text-sm text-on-dawn-soft">Recorded for a different step: <q>{small.recordedFor}</q></p>
          )}
        </>
      ) : (
        <p className="mt-2 font-heading text-2xl font-bold leading-tight sm:text-3xl">{step.text}</p>
      )}

      {!stuck && (
        <div className="mt-5 flex flex-wrap gap-3">
          <button type="button" onClick={() => void done()} disabled={busy !== null}
            className="btn btn-primary flex-1">
            {busy === "done" ? "Saving…" : "Done"}
          </button>
          {!small && (
            <button type="button" onClick={() => setStuck(true)} disabled={busy !== null}
              className="btn btn-outline flex-1">
              I'm stuck
            </button>
          )}
        </div>
      )}

      {stuck && (
        <form className="card mt-5 p-4 text-text" onSubmit={(e) => { e.preventDefault(); void smaller(); }}>
          <label htmlFor="stuck-reason" className="font-heading text-lg font-bold">What's in the way? (optional)</label>
          <textarea id="stuck-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} rows={2}
            placeholder="I don't know how to begin."
            className="field mt-2 block resize-none" />
          {heard && <p className="mt-1 text-sm text-text-secondary">This is what we heard. Fix it if it's wrong before you send it.</p>}
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button type="submit" disabled={busy !== null || recording}
              className="btn btn-primary">
              {busy === "stuck" ? "Finding a smaller step…" : "Give me a smaller step"}
            </button>
            {!props.sample && (
              <button type="button" onClick={() => void toggleMic()} disabled={busy !== null} aria-pressed={recording}
                className="btn btn-outline">
                {recording ? "Stop and write it down" : busy === "hear" ? "Listening…" : "Say it instead"}
              </button>
            )}
            <button type="button" onClick={() => { rec.current?.cancel(); rec.current = null; setRecording(false); setStuck(false); }}
              className="link">Cancel</button>
          </div>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-failed bg-failed-soft p-3 text-text">
          <span className="font-bold text-failed">Couldn't do that. </span>{error}
        </p>
      )}
    </section>
  );
}
