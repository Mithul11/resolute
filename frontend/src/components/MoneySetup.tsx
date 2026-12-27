import { useRef, useState } from "react";
import { ApiError } from "../api";
import { inr, moneyApi, type Preview } from "../money";
import { Steps } from "./Shell";

// The goal, the statement, and what the visitor is willing to cut. Every total is the server's.
export function MoneySetup(props: {
  goal: string;
  onStarted: (id: string) => void;
  onSavedRun: () => void;
  lastRun: string | null; // this browser's last money plan
}) {
  const [goal, setGoal] = useState(props.goal);
  const [preview, setPreview] = useState<Preview | null>(null);
  // The visitor's own file stays in this tab and is sent again with the goal; null means the sample.
  const [file, setFile] = useState<File | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [cuts, setCuts] = useState<Record<string, number>>({});
  const [unused, setUnused] = useState<string[]>([]);
  const [busy, setBusy] = useState<"sample" | "file" | "start" | null>(null);
  const [error, setError] = useState<{ text: string; limit: boolean } | null>(null);

  async function attempt(what: "sample" | "file" | "start", work: () => Promise<void>) {
    setBusy(what);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof ApiError ? { text: e.message, limit: e.status === 429 } : { text: "Try again.", limit: false });
    } finally {
      setBusy(null);
    }
  }

  const read = (own: File | null) => attempt(own ? "file" : "sample", async () => {
    setPreview(null); // never leave another statement's totals beside a file that failed
    setPreview(await (own ? moneyApi.statement(own) : moneyApi.sample()));
    setFile(own);
    setCuts({});
    setUnused([]);
  });

  const start = () => attempt("start", async () => {
    const chosen = Object.fromEntries(Object.entries(cuts).filter(([, amount]) => amount > 0));
    props.onStarted((await moneyApi.start(goal.trim(), chosen, unused, file)).id);
  });

  return (
    <form className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_24rem]" onSubmit={(e) => { e.preventDefault(); void start(); }}>
      <div className="lg:col-span-2">
        <h1 className="text-4xl font-extrabold tracking-tight sm:text-6xl">What are you saving for?</h1>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6">
          <Steps names={["Set up", "Approve", "Results"]} now={0} />
          {props.lastRun && (
            <button type="button" className="link" onClick={() => props.onStarted(props.lastRun!)}>Open my last money plan</button>
          )}
        </div>
      </div>
      <div className="card p-5 sm:p-7 lg:col-start-1">
        <label htmlFor="goal" className="block font-heading text-2xl font-bold">Say what it is and what it costs</label>
        <input id="goal" value={goal} onChange={(e) => setGoal(e.target.value)} maxLength={300} required
          placeholder="Such as: I want a ₹60,000 laptop"
          className="field mt-3 text-xl" />
      </div>

      <section aria-labelledby="statement-title" className="card p-5 sm:p-7 lg:col-start-1">
        <h2 id="statement-title" className="text-2xl font-bold">Your bank statement</h2>
        <p className="mt-1 text-text-secondary">
          The file isn't kept. Its transactions are saved with this run, with personal details removed, and none is
          sent to a language model.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3">
          <button type="button" onClick={() => void read(null)} disabled={busy !== null}
            className="btn btn-outline">
            {busy === "sample" ? "Reading the statement…" : "Use the sample statement"}
          </button>
          <input ref={picker} id="statement" type="file" accept=".csv,text/csv" disabled={busy !== null} className="peer sr-only"
            onChange={(e) => {
              const own = e.target.files?.[0];
              if (own) void read(own).finally(() => { if (picker.current) picker.current.value = ""; });
            }} />
          <label htmlFor="statement"
            className="link peer-focus-visible:outline-3 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-highlight">
            {busy === "file" ? "Reading your statement…" : "Use my own (CSV)"}
          </label>
        </div>
        <p className="mt-2 text-sm text-text-secondary">
          Your own file needs the columns date, description, debit and credit. Up to 2 MB.
        </p>
        {preview && (
          <p className="mt-3 break-words text-sm text-highlight">
            {file ? `Your statement: ${file.name}` : "This is a made-up statement, not a real person's."}
          </p>
        )}

        {preview && (
          <>
            {preview.cuts.length > 0 && (
              <fieldset className="mt-6 space-y-5">
                <legend className="font-heading text-xl font-bold">What could you spend less on?</legend>
                {preview.cuts.map((c) => {
                  const step = Number(c.max_cut) < 500 ? 10 : 100;
                  const chosen = cuts[c.category] ?? 0;
                  return (
                    <label key={c.category} className="block">
                      <span className="flex flex-wrap justify-between gap-x-4">
                        <span>{c.category} <span className="text-sm text-text-secondary">({inr(c.monthly)} a month now)</span></span>
                        <span className="font-bold text-highlight">{chosen ? `${inr(String(chosen))} less` : "No change"}</span>
                      </span>
                      <input type="range" min={0} max={Math.floor(Number(c.max_cut) / step) * step} step={step} value={chosen}
                        aria-label={c.category} aria-valuetext={chosen ? `${inr(String(chosen))} less a month` : "No change"}
                        onChange={(e) => setCuts((all) => ({ ...all, [c.category]: Number(e.target.value) }))}
                        className="mt-1 h-11 w-full accent-highlight" />
                    </label>
                  );
                })}
              </fieldset>
            )}

            {preview.subscriptions.length > 0 && (
              <fieldset className="mt-6">
                <legend className="font-heading text-xl font-bold">Which subscriptions don't you use?</legend>
                <div className="mt-3 flex flex-wrap gap-2">
                  {preview.subscriptions.map((s) => (
                    <label key={s.merchant} className="choice">
                      <input type="checkbox" className="sr-only" checked={unused.includes(s.merchant)}
                        onChange={(e) => setUnused((all) => e.target.checked ? [...all, s.merchant] : all.filter((m) => m !== s.merchant))} />
                      <span aria-hidden="true">{unused.includes(s.merchant) ? "✓" : "+"}</span>{s.merchant}, {inr(s.monthly)} a month
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </>
        )}
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-failed bg-failed-soft p-4 lg:col-start-1">
          <p><span className="font-bold text-failed"><span aria-hidden="true">✕ </span>Couldn't do that. </span>{error.text}</p>
          {error.limit && (
            <button type="button" onClick={props.onSavedRun} className="link">
              See a saved real run
            </button>
          )}
        </div>
      )}

      <div className="bg-dawn rounded-2xl p-5 sm:p-6 lg:sticky lg:top-20 lg:col-start-2 lg:row-span-3 lg:row-start-2">
        <h2 className="text-2xl font-bold">Your month</h2>
        {preview ? (
          <>
            <dl className="card mt-4 grid grid-cols-3 gap-3 p-4 text-text lg:grid-cols-2">
              <div className="col-span-3 lg:col-span-2">
                <dt className="text-text-secondary">Left over</dt>
                <dd className="font-heading text-5xl font-extrabold leading-none text-highlight">{inr(preview.monthly_surplus)}</dd>
              </div>
              <div><dt className="text-sm text-text-secondary">You earn</dt><dd className="font-bold">{inr(preview.monthly_income)}</dd></div>
              <div><dt className="text-sm text-text-secondary">You spend</dt><dd className="font-bold">{inr(preview.monthly_spend)}</dd></div>
            </dl>
            <p className="mt-3 text-on-dawn-soft">Added up by code, not by a model. You'll see the plan first, and nothing runs until you approve it.</p>
          </>
        ) : <p className="mt-2 text-on-dawn-soft">Add a statement, and code works out what you have left each month.</p>}
        <button type="submit" disabled={!goal.trim() || !preview || busy !== null} className="btn btn-primary mt-4 w-full">
          {busy === "start" ? "Starting…" : "Make my money plan"}
        </button>
      </div>
    </form>
  );
}
