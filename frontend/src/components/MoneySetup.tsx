import { useRef, useState } from "react";
import { ApiError } from "../api";
import { inr, moneyApi, type Preview } from "../money";

// The goal, the statement, and what the visitor is willing to cut. Every total is the server's.
export function MoneySetup(props: {
  goal: string;
  onStarted: (id: string) => void;
  onSavedRun: () => void;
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
    <form className="space-y-8" onSubmit={(e) => { e.preventDefault(); void start(); }}>
      <div>
        <h1 className="text-4xl font-extrabold sm:text-5xl">What are you saving for?</h1>
        <label htmlFor="goal" className="mt-3 block text-text-secondary">Say what it is and what it costs.</label>
        <input id="goal" value={goal} onChange={(e) => setGoal(e.target.value)} maxLength={300} required
          placeholder="I want a ₹60,000 laptop"
          className="mt-2 w-full rounded-xl border border-card-border bg-card px-4 py-3 text-xl placeholder:text-text-secondary/70" />
      </div>

      <section aria-labelledby="statement-title" className="rounded-2xl border border-card-border bg-card p-5 sm:p-7">
        <h2 id="statement-title" className="text-2xl font-bold">Your bank statement</h2>
        <p className="mt-1 text-text-secondary">
          The file isn't kept. Its transactions are saved with this run, with personal details removed, and none is
          sent to a language model.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3">
          <button type="button" onClick={() => void read(null)} disabled={busy !== null}
            className="min-h-11 rounded-full border-2 border-text px-5 font-heading text-lg font-bold disabled:opacity-50">
            {busy === "sample" ? "Reading the statement…" : "Use the sample statement"}
          </button>
          <input ref={picker} id="statement" type="file" accept=".csv,text/csv" disabled={busy !== null} className="peer sr-only"
            onChange={(e) => {
              const own = e.target.files?.[0];
              if (own) void read(own).finally(() => { if (picker.current) picker.current.value = ""; });
            }} />
          <label htmlFor="statement"
            className="cursor-pointer rounded-md underline decoration-highlight decoration-2 underline-offset-4 peer-focus-visible:outline-3 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-highlight">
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
            <dl className="mt-5 grid grid-cols-3 gap-3 rounded-xl bg-page/50 p-4">
              {([["You earn", preview.monthly_income], ["You spend", preview.monthly_spend], ["Left over", preview.monthly_surplus]] as const)
                .map(([label, amount]) => (
                  <div key={label}>
                    <dt className="text-sm text-text-secondary">{label}</dt>
                    <dd className="font-heading text-xl font-bold sm:text-2xl">{inr(amount)}</dd>
                  </div>
                ))}
            </dl>
            <p className="mt-1 text-sm text-text-secondary">Each month, added up by code.</p>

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
                        aria-valuetext={chosen ? `${inr(String(chosen))} less a month` : "No change"}
                        onChange={(e) => setCuts((all) => ({ ...all, [c.category]: Number(e.target.value) }))}
                        className="mt-1 h-8 w-full accent-highlight" />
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
                    <label key={s.merchant} className="cursor-pointer rounded-full border border-card-border px-4 py-2 has-checked:border-highlight has-checked:bg-highlight has-checked:text-on-primary has-focus-visible:outline-3 has-focus-visible:outline-highlight">
                      <input type="checkbox" className="sr-only" checked={unused.includes(s.merchant)}
                        onChange={(e) => setUnused((all) => e.target.checked ? [...all, s.merchant] : all.filter((m) => m !== s.merchant))} />
                      <span aria-hidden="true">{unused.includes(s.merchant) ? "✓ " : ""}</span>{s.merchant}, {inr(s.monthly)} a month
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </>
        )}
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-failed bg-card p-4">
          <p><span className="font-bold text-failed">Couldn't do that. </span>{error.text}</p>
          {error.limit && (
            <button type="button" onClick={props.onSavedRun} className="mt-2 underline decoration-highlight decoration-2 underline-offset-4">
              See a saved real run
            </button>
          )}
        </div>
      )}

      <div>
        <button type="submit" disabled={!goal.trim() || !preview || busy !== null}
          className="min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50">
          {busy === "start" ? "Starting…" : "Make my money plan"}
        </button>
        <p className="mt-2 text-sm text-text-secondary">You'll see the plan first. Nothing runs until you approve it.</p>
      </div>
    </form>
  );
}
