import { useState } from "react";
import { api, ApiError, type PlanStep, type Research } from "../api";

// One "look it up" step, done by a Sarvam Managed Agent. Code checked every note it shows.
export function LookItUp(props: {
  task: string;
  step: PlanStep | null; // the step it can do now, or null when there is none
  found: { step: string; result: Research }[];
  onFound: (step: PlanStep, result: Research) => void;
}) {
  const { step } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function look() {
    if (!step) return;
    setBusy(true);
    setError(null);
    try {
      props.onFound(step, await api.research(props.task, step.text));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The look-up didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="look-title" aria-live="polite" className="card p-5">
      <h2 id="look-title" className="text-2xl font-bold">{step ? "Resolute can look this up" : "What Resolute found"}</h2>
      {step && (
        <>
          <p className="mt-1 text-text-secondary">
            A Sarvam agent searches the web for this step. It gets only the task and the step, and it can't do anything but search.
          </p>
          <button type="button" onClick={() => void look()} disabled={busy} className="btn btn-outline mt-4 w-full">
            {busy && <span aria-hidden="true" className="spin size-5 shrink-0 rounded-full border-3 border-highlight border-t-transparent" />}
            {busy ? "Searching, about 20 seconds…" : "Look it up for me"}
          </button>
        </>
      )}
      {error && (
        <p role="alert" className="mt-4 rounded-xl border border-failed bg-failed-soft p-3">
          <span className="font-bold text-failed">Couldn't do that. </span>{error}
        </p>
      )}
      {props.found.map(({ step: text, result }) => (
        <div key={text} className="mt-4">
          <p className="text-text-secondary">For: {text}</p>
          <ul className="mt-2 space-y-3">
            {result.notes.map((note) => (
              <li key={note.text} className="rounded-xl bg-soft p-4">
                <p>{note.text}</p>
                <a href={note.url} target="_blank" rel="noopener noreferrer" className="link break-words">{note.site}</a>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm text-text-secondary">
            Code checked that each link came from the search, and that every number is in the page text the search returned.
            {result.dropped > 0 && ` It dropped ${result.dropped} that didn't pass.`} Open the page before you rely on it.
          </p>
        </div>
      ))}
    </section>
  );
}
