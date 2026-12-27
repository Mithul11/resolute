import { useEffect, useState } from "react";
import { audioOf } from "../api";
import { type Futures, inr, monthYear, months, type Prices, type RunTask, type RunView, type Waiting } from "../money";

const CARD = "card p-5 sm:p-7";

// The checked summary, and a button that reads it aloud. Only the run's id is sent.
export function SummaryCard({ view, onSpoken }: { view: RunView; onSpoken?: () => void }) {
  const { summary } = view;
  const [audio, setAudio] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => () => { if (audio) URL.revokeObjectURL(audio); }, [audio]);
  if (!summary) return null;

  async function listen() {
    setLoading(true);
    setError(null);
    try {
      setAudio(URL.createObjectURL(await audioOf(view.id)));
      onSpoken?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-labelledby="summary-title" className={CARD}>
      <h2 id="summary-title" className="text-2xl font-bold">In short</h2>
      {summary.machine_translated && <p className="mt-1 text-sm text-highlight">Machine translated. The English is below.</p>}
      <p lang={summary.language} className="mt-3 max-w-prose text-lg">{summary.text}</p>
      {summary.english && <p lang="en" className="mt-3 max-w-prose text-text-secondary">{summary.english}</p>}
      {onSpoken && !audio && (
        <button type="button" onClick={() => void listen()} disabled={loading}
          className="btn btn-primary mt-5 max-sm:w-full">
          {loading ? "Getting the audio…" : "Listen"}
        </button>
      )}
      {audio && <audio controls autoPlay src={audio} aria-label="The summary, read aloud" className="mt-5 w-full max-w-md" />}
      {error && <p role="alert" className="mt-3"><span className="font-bold text-failed">No sound. </span>{error}</p>}
    </section>
  );
}

export function FuturesCard({ futures }: { futures: Futures }) {
  const { change_nothing: same, cut_spending: cut, emi } = futures;
  const longest = Math.max(same.months ?? 0, cut.months ?? 0, emi.tenure_months, 1);
  const rows = [
    { name: "Change nothing", months: same.months, does: `Save ${inr(same.monthly)} a month.`, cost: "No extra cost." },
    { name: "Spend less", months: cut.months, does: `Save ${inr(cut.monthly)} a month, with ${inr(cut.total_cut)} of cuts.`,
      cost: Number(cut.total_cut) === 0 ? "You chose no cuts, so this matches changing nothing." : "No extra cost." },
    { name: "Buy now on EMI", months: emi.tenure_months,
      does: `Pay ${inr(emi.emi)} a month, ${inr(emi.total_paid)} in all.`,
      cost: `${inr(emi.extra_interest)} extra in interest. ${emi.fits_in_surplus ? "It fits in what you have left each month." : "It is more than you have left each month."}` },
  ];
  return (
    <section aria-labelledby="futures-title" className="bg-dawn rounded-2xl p-4 sm:p-7">
      <h2 id="futures-title" className="text-3xl font-extrabold sm:text-4xl">Three futures</h2>
      <p className="mt-1 text-on-dawn-soft">Three ways to pay {inr(futures.remaining)}. Code worked out every number.</p>
      <ul className="rise mt-5 grid gap-3 md:grid-cols-3 md:gap-4">
        {rows.map((row) => (
          <li key={row.name} className="card p-4 text-text sm:p-5">
            <p className="flex flex-wrap items-baseline justify-between gap-x-4 md:block">
              <span className="font-heading text-xl font-bold md:block">{row.name}</span>
              <span className="font-heading text-3xl font-extrabold leading-tight text-highlight md:block lg:text-5xl">{months(row.months)}</span>
            </p>
            <div aria-hidden="true" className="mt-2 h-2.5 rounded-full bg-soft">
              <div className="h-full rounded-full bg-highlight" style={{ width: `${((row.months ?? 0) / longest) * 100}%` }} />
            </div>
            <p className="mt-3">{row.does} <span className="text-text-secondary">{row.cost}</span></p>
          </li>
        ))}
      </ul>
      {futures.warnings.map((w) => <p key={w} className="card mt-4 p-3 font-bold text-text">{w}</p>)}
      <p className="card mt-4 px-4 py-2 text-sm text-text-secondary">
        The EMI uses {emi.annual_rate_percent}% interest a year. {futures.notes.join(" ")}
      </p>
    </section>
  );
}

export function WaitingCard({ waiting }: { waiting: Waiting }) {
  const [first] = waiting.options;
  if (!first) return null;
  const rows = [
    { start: "Now", finish: first.start_now_finish, spent: null as string | null },
    ...waiting.options.map((o) => ({
      start: o.delay_months === 1 ? "In 1 month" : `In ${o.delay_months} months`, finish: o.start_later_finish, spent: o.avoidable_spending })),
  ];
  return (
    <section aria-labelledby="waiting-title" className={CARD}>
      <h2 id="waiting-title" className="text-2xl font-bold">What waiting costs</h2>
      <table className="mt-4 w-full text-left">
        <thead className="text-sm text-text-secondary">
          <tr><th scope="col" className="pb-2 font-normal">Start</th><th scope="col" className="pb-2 font-normal">Goal reached</th><th scope="col" className="pb-2 text-right font-normal">Could have been saved</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.start} className="border-t border-card-border">
              <th scope="row" className="py-2 pr-2 font-bold">{r.start}</th>
              <td className="py-2 pr-2">{monthYear(r.finish)}</td>
              <td className="py-2 text-right text-highlight">{r.spent ? inr(r.spent) : "None"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-sm text-text-secondary">{first.assumption}</p>
    </section>
  );
}

const FIRST_FEW = 4;

export function PricesCard({ prices }: { prices: Prices }) {
  const [all, setAll] = useState(false);
  return (
    <section aria-labelledby="prices-title" className={CARD}>
      <h2 id="prices-title" className="text-2xl font-bold">Prices</h2>
      {prices.status === "verified" ? (
        <>
          <p className="mt-1 text-text-secondary">
            Searched for <q>{prices.query}</q> on{" "}
            {new Date(prices.checked_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}. Showing {prices.shown.length} of{" "}
            {prices.found} prices that code found on the page itself.
          </p>
          <ul className="mt-4 divide-y divide-card-border">
            {prices.shown.slice(0, all ? undefined : FIRST_FEW).map((o) => (
              <li key={`${o.url}${o.name}`} className="py-3">
                <p className="flex flex-wrap items-baseline justify-between gap-x-4">
                  <span className="min-w-0 font-bold">{o.name}</span>
                  <span className="font-heading text-xl font-bold text-highlight">{inr(o.price)}</span>
                </p>
                <p className="flex flex-wrap items-center justify-between gap-x-4 text-sm text-text-secondary">
                  <span>
                    {o.budget === "within budget" ? "Within" : "Over"} your budget.{" "}
                    {o.source === "article" ? "From an article" : "From a shop's page"}
                    {o.page_date ? `, dated ${o.page_date}` : o.source === "article" ? " with no date" : ""}.
                    {o.source === "article" && " Check it with the shop."}
                  </span>
                  <a href={o.url} target="_blank" rel="noopener noreferrer" className="link">
                    {o.shop}<span className="sr-only"> (opens in a new tab)</span>
                  </a>
                </p>
              </li>
            ))}
          </ul>
          {prices.shown.length > FIRST_FEW && !all && (
            <button type="button" className="btn btn-outline mt-3" onClick={() => setAll(true)}>Show all {prices.shown.length}</button>
          )}
        </>
      ) : prices.status === "entered_by_you" ? (
        <p className="mt-2"><span className="font-bold text-highlight">{inr(prices.price)}</span>, entered by you. The live search failed, so code hasn't checked this price.</p>
      ) : (
        <p className="mt-2">There are no live prices in this run. The search failed, and you chose to go on without one.</p>
      )}
    </section>
  );
}

const STATUS: Record<string, string> = {
  verified: "Verified", entered_by_you: "Entered by you", no_live_prices: "No live prices", failed: "Failed", skipped: "Skipped",
};
const sentence = (name: string) => { const s = name.replaceAll("_", " "); return s[0].toUpperCase() + s.slice(1); };

export function ProofCard({ tasks }: { tasks: RunTask[] }) {
  return (
    <section aria-labelledby="proof-title" className={CARD}>
      <h2 id="proof-title" className="text-2xl font-bold">Proof</h2>
      <p className="mt-1 text-text-secondary">A task counts as verified only when code's own checks pass. Open one to see them.</p>
      <div className="mt-4 space-y-3">
        {tasks.map((t) => (
          <details key={t.id} className="rounded-xl bg-soft">
            <summary className="min-h-11 p-4">
              <span className="font-bold">{t.title}</span>{" "}
              <span className={t.status === "verified" ? "text-verified" : t.status === "failed" ? "text-failed" : "text-highlight"}>
                <span aria-hidden="true">{t.status === "verified" ? "✓ " : t.status === "failed" ? "✕ " : "• "}</span>
                {STATUS[t.status] ?? sentence(t.status)}
              </span>
              {t.checks.length > 0 && <span className="text-sm text-text-secondary">, {t.checks.length} {t.checks.length === 1 ? "check" : "checks"}</span>}
            </summary>
            {t.error && <p className="px-4 pb-3">{t.error}</p>}
            <ul className="space-y-2 px-4 pb-4 text-sm empty:hidden">
              {t.checks.map((c, n) => (
                <li key={n} className="grid grid-cols-[1.25rem_1fr] gap-2">
                  <span className={c.passed ? "text-verified" : "text-failed"} aria-hidden="true">{c.passed ? "✓" : "✕"}</span>
                  <span className="min-w-0 break-words">
                    <span className="font-bold">{sentence(c.name)}</span> {c.passed ? "passed" : "failed"}.{" "}
                    <span className="text-text-secondary">{c.detail}</span>
                  </span>
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
    </section>
  );
}
