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
  const [over, setOver] = useState(false); // a file is being dragged over the area
  const [busy, setBusy] = useState<"sample" | "file" | "start" | null>(null);
  const [error, setError] = useState<{ text: string; limit: boolean; file: boolean } | null>(null);

  async function attempt(what: "sample" | "file" | "start", work: () => Promise<void>) {
    setBusy(what);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof ApiError ? { text: e.message, limit: e.status === 429, file: what === "file" } : { text: "Try again.", limit: false, file: what === "file" });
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

  function pick(own: File | undefined) {
    if (own) void read(own).finally(() => { if (picker.current) picker.current.value = ""; });
  }

  const missing = [!goal.trim() && "say what you want", !preview && "add a statement"].filter(Boolean).join(" and ");
  const start = () => attempt("start", async () => {
    const chosen = Object.fromEntries(Object.entries(cuts).filter(([, amount]) => amount > 0));
    props.onStarted((await moneyApi.start(goal.trim(), chosen, unused, file)).id);
  });

  return (
    <form className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_26rem]" onSubmit={(e) => { e.preventDefault(); void start(); }}>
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
        <div className="mt-4 grid gap-4 sm:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
          <div>
            <input ref={picker} id="statement" type="file" accept=".csv,text/csv" disabled={busy !== null} className="peer sr-only"
              onChange={(e) => pick(e.target.files?.[0])} />
            <label htmlFor="statement" data-over={over}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); if (busy === null) pick(e.dataTransfer.files[0]); }}
              className="drop h-full peer-focus-visible:outline-3 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-highlight">
              <span className="font-heading text-xl font-bold text-highlight">{busy === "file" ? "Reading your statement…" : "Upload my statement"}</span>
              <span>Choose your bank's CSV file, or drop it here</span>
              <span className="text-sm text-text-secondary">One whole month or more, up to 2 MB</span>
            </label>
          </div>
          <button type="button" onClick={() => void read(null)} disabled={busy !== null}
            className="flex min-h-24 flex-col items-center justify-center gap-1 rounded-2xl border-[1.5px] border-field p-4 text-center hover:border-highlight disabled:opacity-60">
            <span className="font-heading text-xl font-bold">{busy === "sample" ? "Reading the statement…" : "Use the sample statement"}</span>
            <span className="text-sm text-text-secondary">Made up, so you can try it now</span>
          </button>
        </div>
        {error?.file && <Failed error={error} />}
        {preview && (
          <p role="status" className="mt-4 break-words rounded-xl bg-verified-soft p-3">
            <span className="font-bold text-verified"><span aria-hidden="true">✓ </span>Read {preview.transactions} transactions</span>{" "}
            from {file ? file.name : "the sample statement, which is not a real person's"}.
          </p>
        )}

        {preview && (
          <>
            {preview.cuts.length === 0 && preview.subscriptions.length === 0 && (
              <p className="mt-4 text-text-secondary">Code found no food delivery, shopping, entertainment or subscriptions to cut. You can still make the plan.</p>
            )}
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

      {error && !error.file && <div className="lg:col-start-1"><Failed error={error} onSavedRun={props.onSavedRun} /></div>}

      <div className="bg-dawn rounded-2xl p-5 sm:p-6 lg:sticky lg:top-20 lg:col-start-2 lg:row-span-3 lg:row-start-1">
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
        {missing && <p className="mt-2 rounded-lg bg-night px-3 py-2 text-sm text-on-dawn">Next: {missing}.</p>}
      </div>
    </form>
  );
}

function Failed({ error, onSavedRun }: { error: { text: string; limit: boolean }; onSavedRun?: () => void }) {
  return (
    <div role="alert" className="mt-4 rounded-xl border border-failed bg-failed-soft p-4">
      <p><span className="font-bold text-failed"><span aria-hidden="true">✕ </span>Couldn't do that. </span>{error.text}</p>
      {error.limit && onSavedRun && <button type="button" onClick={onSavedRun} className="link">See a saved real run</button>}
    </div>
  );
}
