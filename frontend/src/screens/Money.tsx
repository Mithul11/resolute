import { useState } from "react";
import { BuiltWith } from "../components/BuiltWith";
import { FuturesCard, PricesCard, ProofCard, SummaryCard, WaitingCard } from "../components/MoneyResults";
import { MoneySetup } from "../components/MoneySetup";
import { EventLog, Question } from "../components/RunProgress";
import { isFinished, moneyApi, type Reply, type RunEvent, type RunView, type SavedRun, useRun } from "../money";

// The Sarvam models this run really called, read from its own events.
function modelsUsed(events: RunEvent[], spoken: boolean): string[] {
  const had = (type: string) => events.some((e) => e.type === type);
  return [
    ...(had("goal_understood") ? ["Sarvam-105B"] : []),
    ...(had("summary_translated") ? ["Mayura"] : []),
    ...(spoken ? ["Bulbul"] : []),
  ];
}

function Results({ view, events, saved, onSpoken }: { view: RunView; events: RunEvent[]; saved?: boolean; onSpoken?: () => void }) {
  const { futures, waiting, prices, reminders } = view.result;
  return (
    <>
      <SummaryCard view={view} onSpoken={saved ? undefined : onSpoken} />
      {futures && <FuturesCard futures={futures} />}
      {waiting && <WaitingCard waiting={waiting} />}
      {prices && <PricesCard prices={prices} />}
      {reminders?.file && !saved && (
        <p>
          <a href={reminders.file} download className="underline decoration-highlight decoration-2 underline-offset-4">
            Add the saving reminders to my calendar
          </a>
        </p>
      )}
      {view.tasks.length > 0 && <ProofCard tasks={view.tasks} />}
      <details className="rounded-2xl border border-card-border p-5">
        <summary className="cursor-pointer font-heading text-lg font-bold">Everything that happened in this run</summary>
        <div className="mt-4"><EventLog events={events} live={false} /></div>
      </details>
    </>
  );
}

function LiveRun(props: { id: string; onAgain: (goal: string) => void }) {
  const { view, events, error, missing, reply } = useRun(props.id);
  const [replyError, setReplyError] = useState<string | null>(null);
  const [spoken, setSpoken] = useState(false);
  const finished = view !== null && isFinished(view);
  const ask = view && !view.busy ? view.awaiting : null;
  const incomplete = view?.status === "needs_input"; // such as a goal with no price: they add it and go again
  const again = (
    <button type="button" onClick={() => props.onAgain(incomplete ? view.goal : "")} className="min-h-11 rounded-full border-2 border-text px-5 font-heading text-lg font-bold">
      {incomplete ? "Change my goal" : "Start another goal"}
    </button>
  );

  async function answer(value: Reply) {
    setReplyError(null);
    try { await reply(value); } catch (e) { setReplyError((e as Error).message); }
  }

  if (missing) {
    return (
      <>
        <h1 className="text-4xl font-extrabold">This run isn't here any more</h1>
        <p>The link may be wrong, or the run is gone.</p>
        {again}
      </>
    );
  }
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <h1 className="min-w-0 break-words text-4xl font-extrabold sm:text-5xl">{view?.goal ?? "Your money plan"}</h1>
        <BuiltWith used={modelsUsed(events, spoken)} />
      </div>

      {finished && view.status !== "done" && (
        <div role="status" className="rounded-2xl border-2 border-highlight bg-card p-5">
          <h2 className="text-2xl font-bold">{view.status === "cancelled" ? "Stopped" : incomplete ? "Your goal needs one more thing" : "This run didn't finish"}</h2>
          <p className="mt-2 whitespace-pre-line">{view.message ?? "Something went wrong. Start the goal again."}</p>
        </div>
      )}
      {finished ? (
        <Results view={view} events={events} onSpoken={() => setSpoken(true)} />
      ) : (
        <>
          {ask && <Question key={ask.kind === "price" ? `price-${ask.again}` : ask.kind} ask={ask} onReply={answer} />}
          <section aria-labelledby="live-title" className="rounded-2xl border border-card-border bg-card p-5 sm:p-7">
            <h2 id="live-title" className="text-2xl font-bold">{ask ? "So far" : "Working on it"}</h2>
            <div className="mt-4">
              {events.length === 0 && <p className="text-text-secondary">Reading your goal…</p>}
              <EventLog events={events} live />
            </div>
          </section>
        </>
      )}
      {(replyError || error) && (
        <p role="alert" className="rounded-xl border border-failed bg-card p-3">
          <span className="font-bold text-failed">Couldn't do that. </span>{replyError ?? error}
        </p>
      )}
      {finished && again}
    </>
  );
}

export function Money(props: {
  goal: string;
  runId: string | null;
  onRun: (id: string) => void;
  onAgain: (goal: string) => void;
  onBack: () => void;
}) {
  const [saved, setSaved] = useState<SavedRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function showSaved() {
    setError(null);
    try {
      setSaved(await moneyApi.savedRun());
      window.scrollTo(0, 0);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="min-h-dvh">
      <header className="mx-auto max-w-3xl px-5 pt-5 sm:px-8">
        <button type="button" onClick={props.onBack} className="font-heading text-2xl font-extrabold">Resolute</button>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto max-w-3xl space-y-8 px-5 pb-16 pt-8 outline-none sm:px-8">
        {props.runId ? (
          <LiveRun key={props.runId} id={props.runId} onAgain={props.onAgain} />
        ) : saved ? (
          <>
            <p role="status" className="rounded-xl border border-highlight p-4">
              <span className="font-bold text-highlight">Saved run, not live. </span>
              Today's limit is reached, so this is a real run from{" "}
              {new Date(saved.saved_at).toLocaleDateString("en-IN", { dateStyle: "long" })}.
            </p>
            <h1 className="text-4xl font-extrabold sm:text-5xl">{saved.view.goal}</h1>
            <Results view={saved.view} events={saved.events} saved />
          </>
        ) : (
          <MoneySetup goal={props.goal} onStarted={props.onRun} onSavedRun={() => void showSaved()} />
        )}
        {error && <p role="alert" className="rounded-xl border border-failed bg-card p-3">{error}</p>}
      </main>
    </div>
  );
}
