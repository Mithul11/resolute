import { type ReactNode, useEffect, useRef, useState } from "react";
import type { Approval, PriceQuestion, Release, Reply, RunEvent } from "../money";

const VALUE_LABEL: Record<string, string> = {
  price: "Price", already_saved: "Already saved", annual_rate_percent: "EMI interest, a year", tenure_months: "EMI length",
  cuts: "Spending cuts", unused_subscriptions: "Subscriptions to drop", search_query: "Price search",
};
const source = (from: string) =>
  from === "default" ? "assumed" : from.startsWith("you (") ? "you chose" : from.startsWith("built by code") ? "written by code" : from;

type Line = { mark: "ok" | "bad" | "note"; text: string } | null;

// One saved event as a plain sentence. Retries and rejections are never hidden.
function describe(event: RunEvent, title: (id: unknown) => string): Line {
  const d = event.data as Record<string, any>;
  const note = (text: string): Line => ({ mark: "note", text });
  switch (event.type) {
    case "goal_understood": return note(`Goal understood: ${d.title}${d.price ? `, ${d.price}` : ""}.`);
    case "plan_rejected": return note(`Code sent the model's plan back: ${(d.errors ?? []).join(" ")}`);
    case "plan_ready": return note(`The plan is ready, with ${d.tasks?.length} tasks.`);
    case "approval_needed": return note("Waiting for your answer.");
    case "task_started": return note(`${title(d.task)}: ${d.attempt > 1 ? "trying again" : "started"}.`);
    case "task_retry": return note(d.retry ? `That didn't work: ${d.reason} Retry ${d.retry} in ${d.wait_seconds} s.` : `Running it again: ${d.reason}`);
    case "prices_found": return note(`${d.kept} prices found. ${d.left_out} more were left out because code couldn't confirm them.`);
    case "check_passed": return { mark: "ok", text: `Code ran ${d.checks?.length} checks. All passed.` };
    case "check_failed": return { mark: "bad", text: `A check failed: ${(d.failed ?? []).map((f: any) => f.detail).join("; ")}` };
    case "task_verified": return { mark: "ok", text: `${title(d.task)}: verified.` };
    case "task_failed": return { mark: "bad", text: `${title(d.task)}: ${d.error}` };
    case "recovery_chosen": return note(`Next: ${d.choice}.`);
    case "price_unclear": return note(d.message);
    case "price_entered": return note(`You entered ${d.price}.`);
    case "continued_without_prices": return note("Going on without live prices.");
    case "artifact_released": return { mark: "ok", text: "Calendar file made, with your approval." };
    case "release_rejected": return note(d.message);
    case "summary_rejected": return note(`Code sent the model's summary back: ${d.reason}.`);
    case "summary_written": return note("Summary written from fixed sentences.");
    case "summary_translated": return note("Summary translated by Mayura.");
    case "run_finished": return d.status === "done" ? { mark: "ok", text: "Finished." } : { mark: "bad", text: "The run ended." };
    default: return null;
  }
}

const MARK = {
  ok: <span className="text-verified" aria-hidden="true">✓</span>,
  bad: <span className="text-failed" aria-hidden="true">✕</span>,
  note: <span className="text-text-secondary" aria-hidden="true">•</span>,
};

export function EventLog({ events, live }: { events: RunEvent[]; live: boolean }) {
  const ready = events.find((e) => e.type === "plan_ready")?.data.tasks as { id: string; title: string }[] | undefined;
  const title = (id: unknown) => ready?.find((t) => t.id === id)?.title ?? "This task";
  const lines = events.map((e, n) => ({ key: e.id ?? n, line: describe(e, title) }));
  return (
    <ol role={live ? "log" : undefined} aria-label="What is happening" className="space-y-2">
      {lines.map(({ key, line }) => line && (
        <li key={key} className="grid grid-cols-[1.25rem_1fr] gap-2">
          {MARK[line.mark]}
          <span className="min-w-0 break-words">{line.mark === "bad" && <span className="sr-only">Failed: </span>}{line.text}</span>
        </li>
      ))}
    </ol>
  );
}

function QuestionCard({ title, children }: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []); // it appears while the visitor waits, so bring them to it
  return (
    <section aria-labelledby="question" className="rounded-2xl border-2 border-highlight bg-card p-5 sm:p-7">
      <h2 id="question" ref={heading} tabIndex={-1} className="scroll-mt-6 text-2xl font-bold outline-none">{title}</h2>
      {children}
    </section>
  );
}

const PRIMARY = "min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50";
const SECOND = "min-h-12 rounded-full border-2 border-text px-6 font-heading text-lg font-bold disabled:opacity-50";

// The run is paused on a question: approve the plan, approve the file, or type a price.
export function Question(props: {
  ask: Approval | Release | PriceQuestion;
  onReply: (answer: Reply) => Promise<void>;
}) {
  const { ask } = props;
  const [busy, setBusy] = useState(false);
  const [price, setPrice] = useState("");
  const send = async (answer: Reply) => {
    setBusy(true);
    try { await props.onReply(answer); } finally { setBusy(false); }
  };

  if (ask.kind === "price") {
    return (
      <QuestionCard title="Do you know a price?">
        <p className="mt-2 text-text-secondary">
          The live price search failed. {ask.again ? "We couldn't read one price in your answer. Type a single amount." : "Type a price you found, or go on without one."}
        </p>
        <form className="mt-4" onSubmit={(e) => { e.preventDefault(); void send({ price: price.trim() }); }}>
          <label htmlFor="price" className="block text-sm text-text-secondary">Price{ask.item ? ` of the ${ask.item}` : ""}</label>
          <input id="price" value={price} onChange={(e) => setPrice(e.target.value)} maxLength={40} inputMode="decimal" placeholder="54,990"
            className="mt-1 w-full max-w-xs rounded-lg border border-card-border bg-page/50 px-3 py-2 text-xl placeholder:text-text-secondary/70" />
          <div className="mt-5 flex flex-wrap gap-3">
            <button type="submit" disabled={busy || !price.trim()} className={PRIMARY}>Use this price</button>
            <button type="button" disabled={busy} onClick={() => void send({ price: "" })} className={SECOND}>Go on without a price</button>
          </div>
        </form>
      </QuestionCard>
    );
  }

  const isPlan = ask.kind === "plan";
  return (
    <QuestionCard title={isPlan ? "Is this plan right?" : "Make the calendar file?"}>
      {isPlan ? (
        <>
          <p className="mt-1 text-text-secondary">
            {ask.goal}. {ask.made_by.startsWith("code") ? "The model's plans didn't pass code's checks, so this is code's fixed plan." : "Sarvam-105B made this plan, and code checked it."}
          </p>
          <ol className="mt-4 list-decimal space-y-1 pl-5 marker:font-bold marker:text-highlight">
            {ask.tasks.map((t) => <li key={t.id}>{t.title}</li>)}
          </ol>
          <dl className="mt-5 grid gap-x-6 gap-y-3 rounded-xl bg-page/50 p-4 sm:grid-cols-2">
            {ask.values.filter((v) => VALUE_LABEL[v.name]).map((v) => (
              <div key={v.name}>
                <dt className="text-sm text-text-secondary">{VALUE_LABEL[v.name]} ({source(v.source)})</dt>
                <dd className="font-bold">{v.shown}</dd>
              </div>
            ))}
          </dl>
        </>
      ) : <p className="mt-2 text-lg">{ask.preview}. You can add the file to any calendar.</p>}
      <div className="mt-6 flex flex-wrap gap-3">
        <button type="button" disabled={busy} onClick={() => void send({ approve: true })} className={PRIMARY}>
          {isPlan ? "Yes, run this plan" : "Yes, make the file"}
        </button>
        <button type="button" disabled={busy} onClick={() => void send({ approve: false })} className={SECOND}>
          {isPlan ? "No, stop here" : "No, leave it out"}
        </button>
      </div>
      {isPlan && <p className="mt-2 text-sm text-text-secondary">Nothing runs until you say yes. Resolute never buys or pays for anything.</p>}
    </QuestionCard>
  );
}
