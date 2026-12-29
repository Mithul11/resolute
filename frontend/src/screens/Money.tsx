import { useEffect, useState } from "react";
import { BuiltWith } from "../components/BuiltWith";
import { FuturesCard, PricesCard, ProofCard, SummaryCard, WaitingCard } from "../components/MoneyResults";
import { MoneySetup } from "../components/MoneySetup";
import { EventLog, latest, Question } from "../components/RunProgress";
import { RunStages } from "../components/RunStages";
import { Page, Problem } from "../components/Shell";
import { lastMoneyRun, forgetMoneyRun } from "../saved";
import { isFinished, moneyApi, type Reply, type RunEvent, type RunView, type SavedRun, useRun } from "../money";

const STEPS = ["Set up", "Approve", "Results"];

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
      {futures && <FuturesCard futures={futures} />}
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="min-w-0 space-y-6">
          <SummaryCard view={view} onSpoken={saved ? undefined : onSpoken} />
          {waiting && <WaitingCard waiting={waiting} />}
          {reminders?.file && !saved && (
            <a href={reminders.file} download className="btn btn-outline max-sm:w-full">Add the saving reminders to my calendar</a>
          )}
        </div>
        <div className="min-w-0 space-y-6">
          {prices && <PricesCard prices={prices} />}
          {view.tasks.length > 0 && <ProofCard tasks={view.tasks} />}
        </div>
      </div>
      <History events={events} />
    </>
  );
}

function History({ events }: { events: RunEvent[] }) {
  return (
    <details className="card">
      <summary className="min-h-11 p-5 font-heading text-lg font-bold">Everything that happened in this run</summary>
      <div className="px-5 pb-5"><EventLog events={events} /></div>
    </details>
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
    <button type="button" onClick={() => props.onAgain(incomplete ? view.goal : "")} className="btn btn-outline">
      {incomplete ? "Change my goal" : "Start another goal"}
    </button>
  );

  async function answer(value: Reply) {
    setReplyError(null);
    try { await reply(value); } catch (e) { setReplyError((e as Error).message); }
  }

  useEffect(() => { if (missing) forgetMoneyRun(); }, [missing]);
  if (missing) {
    return (
      <Page title="This run isn't here any more">
        <div className="card space-y-4 p-5 sm:p-7"><p>The link may be wrong, or the run is gone.</p>{again}</div>
      </Page>
    );
  }
  return (
    <Page title={view?.goal ?? "Your money plan"} steps={STEPS} aside={<BuiltWith used={modelsUsed(events, spoken)} />}
      now={view?.status === "done" ? 3 : events.some((e) => e.type === "task_started") ? 2 : 1}>

      {finished && view.status !== "done" && (
        <div role="status" className="card border-highlight p-5 sm:p-7">
          <h2 className="text-2xl font-bold">{view.status === "cancelled" ? "Stopped" : incomplete ? "Your goal needs one more thing" : "This run didn't finish"}</h2>
          <p className="mt-2 whitespace-pre-line">{view.message ?? "Something went wrong. Start the goal again."}</p>
        </div>
      )}
      {finished ? (
        <Results view={view} events={events} onSpoken={() => setSpoken(true)} />
      ) : (
        <>
          {ask && <Question key={ask.kind === "price" ? `price-${ask.again}` : ask.kind} ask={ask} onReply={answer} />}
          <RunStages view={view} events={events} now={latest(events) ?? "Reading your goal…"} />
          {events.length > 0 && <History events={events} />}
        </>
      )}
      {(replyError || error) && <Problem>{replyError ?? error}</Problem>}
      {finished && again}
    </Page>
  );
}

export function Money(props: {
  goal: string;
  runId: string | null;
  onRun: (id: string) => void;
  onAgain: (goal: string) => void;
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

  if (props.runId) return <LiveRun key={props.runId} id={props.runId} onAgain={props.onAgain} />;
  if (saved) {
    return (
      <Page title={saved.view.goal} steps={STEPS} now={3}>
        <p role="status" className="card p-4">
          <span className="font-bold text-highlight">Saved run, not live. </span>
          Today's limit is reached, so this is a real run from{" "}
          {new Date(saved.saved_at).toLocaleDateString("en-IN", { dateStyle: "long" })}.
        </p>
        <Results view={saved.view} events={saved.events} saved />
      </Page>
    );
  }
  const last = lastMoneyRun();
  return (
    <Page title="What are you saving for?" steps={STEPS} now={0} aside={last && (
      <button type="button" onClick={() => props.onRun(last)} className="min-h-11 font-bold underline underline-offset-4">Open my last money plan</button>
    )}>
      <MoneySetup goal={props.goal} onStarted={props.onRun} onSavedRun={() => void showSaved()} />
      {error && <Problem>{error}</Problem>}
    </Page>
  );
}
