import { useEffect, useState } from "react";
import { api, ApiError, type Features, type Kind, type PlanResult, type Research } from "../api";
import { BuiltWith } from "../components/BuiltWith";
import { CheckIn } from "../components/CheckIn";
import { ConfirmCard } from "../components/ConfirmCard";
import { LookItUp } from "../components/LookItUp";
import { Page, Problem, Steps } from "../components/Shell";
import { StepsCard } from "../components/StepsCard";
import type { Run } from "../run";
import { loadPlan, type Row, savePlan, type Target } from "../saved";
import planSample from "../samples/plan.json";
import sheetSample from "../samples/tasksheet.json";

const KINDS: [Kind, string][] = [["task", "Task"], ["money_goal", "Money goal"], ["thought", "Just a thought"]];

export function Plan(props: {
  run: Run; features: Features | null; sample: boolean; onForget: () => void; onUse: (product: string) => void;
  onMoney: (goal: string) => void;
}) {
  const { run } = props;
  // The visitor's own plan is kept in this browser, so it is still here after a reload.
  const [kept] = useState(() => (props.sample ? null : loadPlan()?.state ?? null));
  const sorted = new Map(run.sort?.items.map((s) => [s.id, s]) ?? []);
  const [rows, setRows] = useState<Row[]>(() => kept?.rows ??
    (run.mind?.items ?? []).map((i) => {
      const s = sorted.get(i.id);
      return { ...i, kind: s?.kind ?? null, sure: s?.kind ? s.probability : null };
    }),
  );
  const [title, setTitle] = useState(kept?.title ?? run.sheet?.title ?? "");
  const [due, setDue] = useState(kept?.due ?? run.sheet?.due_date ?? "");
  const [confirmed, setConfirmed] = useState(kept?.confirmed ?? false);
  const update = (id: string, change: Partial<Row>) =>
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...change } : r)));

  const listReady = rows.length > 0 && rows.every((r) => r.text.trim() && r.kind);
  const sheetReady = !run.sheet || title.trim().length > 0;

  // What can be planned: each confirmed task, and the task sheet with its confirmed date and items.
  const on = (name: string) => props.features?.features[name] === true;
  const targets: Target[] = !on("task_plan") ? [] : [
    ...rows.filter((r) => r.kind === "task").map((r) => ({
      key: r.id, label: r.text.trim(), request: { task: r.text.trim(), due_words: r.due_words } })),
    ...(run.sheet && title.trim() ? [{
      key: "sheet", label: title.trim(),
      request: { task: title.trim(), due_date: due || null, required_items: run.sheet.required_items } }] : []),
  ];
  const moneyGoals = on("money") ? rows.filter((r) => r.kind === "money_goal").map((r) => r.text.trim()) : [];
  const [target, setTarget] = useState<Target | null>(kept?.target ?? null);
  const [plan, setPlan] = useState<PlanResult | null>(kept?.plan ?? null);
  const [approved, setApproved] = useState(kept?.approved ?? false);
  const [current, setCurrent] = useState<number | null>(kept?.current ?? null);
  const [finished, setFinished] = useState<string[]>(kept?.finished ?? []);
  const [found, setFound] = useState<Record<string, Research>>(kept?.found ?? {}); // by step text
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!props.sample) savePlan(run, { rows, title, due, confirmed, target, plan, approved, current, finished, found });
  }, [props.sample, run, rows, title, due, confirmed, target, plan, approved, current, finished, found]);

  const moveTo = (next: number | null) => {
    setCurrent(next);
    if (next === null && target) setFinished((all) => [...all, target.key]);
  };

  async function makePlan(t: Target, dueDate?: string) {
    if (t.key !== target?.key) setPlan(null);
    setTarget(t);
    setError(null);
    setBusy(true);
    try {
      const result = props.sample
        ? ((t.key === "sheet" ? sheetSample.plan : planSample.plan) as PlanResult)
        : await api.plan(dueDate ? { ...t.request, due_words: null, due_date: dueDate } : t.request);
      setPlan(result);
      // The sample plans were recorded from real calls, so they name the same products.
      props.onUse("Sarvam-105B");
      if (result.how === "rescue") props.onUse("Token Factory");
      setApproved(false);
      setCurrent(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The plan couldn't be made. Try again.");
    } finally {
      setBusy(false);
    }
  }

  function confirm() {
    setConfirmed(true);
    if (targets.length === 1) void makePlan(targets[0]);
    else if (targets.length === 0 && moneyGoals.length === 1) props.onMoney(moneyGoals[0]);
  }

  async function downloadCalendar() {
    if (!plan) return;
    setError(null);
    try {
      const file = await api.calendar(plan.task, plan.steps, plan.due_date);
      const url = URL.createObjectURL(file);
      const a = Object.assign(document.createElement("a"), { href: url, download: "resolute-plan.ics" });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The calendar file couldn't be made.");
    }
  }

  const working = plan !== null && approved && current !== null;
  const others = targets.filter((t) => t.key !== target?.key && !finished.includes(t.key));
  // A "look it up" step can be done by a Sarvam agent, once per step.
  const here = working ? plan.steps.find((s) => s.n === current) : undefined;
  const canLook = here?.type === "research" && !found[here.text] && !props.sample && on("research") ? here : null;
  const notes = (plan?.steps ?? []).filter((s) => found[s.text]).map((s) => ({ step: s.text, result: found[s.text] }));
  const canSwitch = !working && others.length > 0;

  const choices = (
    <ul className="grid gap-3 sm:grid-cols-[repeat(auto-fit,minmax(16rem,1fr))]">
      {canSwitch && others.map((t) => (
        <li key={t.key}>
          <button type="button" onClick={() => void makePlan(t)} disabled={busy} className={CHOICE}>
            <span className="font-heading text-xl font-bold leading-tight">{t.label}</span>
            <span className="text-text-secondary">Plan this task</span>
          </button>
        </li>
      ))}
      {moneyGoals.map((text) => (
        <li key={text}>
          <button type="button" onClick={() => props.onMoney(text)} className={CHOICE}>
            <span className="font-heading text-xl font-bold leading-tight">{text}</span>
            <span className="text-text-secondary">See when you can afford it</span>
          </button>
        </li>
      ))}
    </ul>
  );

  return (
    <Page>
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">
            {!confirmed ? "Did we get this right?" : working ? "One step at a time" : plan ? "Your plan" : "Which one first?"}
          </h1>
          <div className="mt-3"><Steps names={["Check", "Plan", "Do"]} now={!confirmed ? 0 : plan && approved ? 2 : 1} /></div>
        </div>
        <BuiltWith used={run.used} />
      </div>

      {!confirmed && run.mind && (
        <ConfirmCard
          id="list"
          title="Your list"
          intro={run.mind.heard ? <>We heard: <q className="text-text">{run.mind.heard}</q></> : "Check each item. Change anything that's wrong."}
          confirmLabel="This is right"
          disabled={!listReady || !sheetReady}
          onConfirm={confirm}
        >
          {run.mind.note && <p className="text-highlight">{run.mind.note}</p>}
          <div className="grid gap-4 md:grid-cols-2">
            {rows.map((row, n) => (
              <fieldset key={row.id} className="rounded-xl bg-soft p-4">
                <legend className="sr-only">Item {n + 1}</legend>
                <label className="sr-only" htmlFor={`item-${row.id}`}>What item {n + 1} is</label>
                <textarea
                  id={`item-${row.id}`}
                  value={row.text}
                  onChange={(e) => update(row.id, { text: e.target.value })}
                  maxLength={200}
                  rows={1}
                  className="field block resize-none font-bold field-sizing-content"
                />
                {row.due_words && <p className="mt-2">Due: <span className="font-bold text-highlight">{row.due_words}</span></p>}
                <div role="radiogroup" aria-label={`Kind of item ${n + 1}`} className="mt-3 flex flex-wrap gap-2">
                  {KINDS.map(([kind, label]) => (
                    <label key={kind} className="choice">
                      <input type="radio" name={`kind-${row.id}`} value={kind} checked={row.kind === kind}
                        onChange={() => update(row.id, { kind, sure: null })} className="sr-only" />
                      {label}
                    </label>
                  ))}
                </div>
                <p className="mt-2 text-sm text-text-secondary">
                  {row.kind === null ? "We weren't sure. Which is it?"
                    : row.sure !== null ? `Prism is ${Math.round(row.sure * 100)}% sure. Change it if it's wrong.`
                    : "You chose this."}
                </p>
              </fieldset>
            ))}
          </div>
        </ConfirmCard>
      )}

      {!confirmed && run.sheet && (
        <ConfirmCard
          id="sheet"
          title="Your task sheet"
          intro={run.mind ? "Check the title and the date. The button above confirms both." : "Check the title and the date."}
          confirmLabel={run.mind ? undefined : "This is right"}
          disabled={!sheetReady}
          onConfirm={run.mind ? undefined : confirm}
        >
          <div className="grid gap-4 md:grid-cols-[2fr_1fr]">
            <label className="block" htmlFor="sheet-title">
              <span className="text-text-secondary">Title</span>
              <input id="sheet-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} className="field mt-1" />
            </label>
            <label className="block" htmlFor="sheet-due">
              <span className="text-text-secondary">
                Due date{run.sheet.due_date_printed && <> (the sheet says <q className="text-text">{run.sheet.due_date_printed}</q>)</>}
              </span>
              <input id="sheet-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} className="field mt-1" />
            </label>
          </div>
          {run.sheet.notes.map((note) => <p key={note} className="text-highlight">{note}</p>)}
          {run.sheet.required_items.length > 0 && (
            <div>
              <h3 className="text-lg font-bold">The work must include</h3>
              <ul className="mt-1 list-disc pl-5 text-text-secondary">
                {run.sheet.required_items.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          )}
        </ConfirmCard>
      )}

      {confirmed && targets.length === 0 && moneyGoals.length === 0 && (
        <p className="card p-5">
          {on("task_plan") ? "There's no task here to plan. Go to Home and say or type one." : "Planning is turned off right now."}
        </p>
      )}

      {error && <Problem>{error}</Problem>}

      {confirmed && busy && !plan && (
        <p role="status" className="bg-dawn flex items-center gap-3 rounded-2xl p-6 font-heading text-2xl font-bold sm:p-10">
          <span aria-hidden="true" className="spin size-6 shrink-0 rounded-full border-3 border-on-dawn border-t-transparent" />
          Making a plan with a small first step…
        </p>
      )}

      {confirmed && !plan && !busy && targets.length + moneyGoals.length > 0 && (
        <div className="bg-dawn rounded-2xl p-5 sm:p-10"><div className="rise text-text">{choices}</div></div>
      )}

      {plan && target && (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_26rem] lg:grid-rows-[auto_1fr]">
          {working && on("check_in") && (
            <div className="space-y-6 lg:col-start-2">
              <CheckIn key={current} task={plan.task} steps={plan.steps} current={current} sample={props.sample}
                onCurrent={moveTo} onUse={props.onUse} />
              {(canLook || notes.length > 0) && (
                <LookItUp key={`look-${current}`} task={plan.task} step={canLook} found={notes}
                  onFound={(step, result) => { setFound((all) => ({ ...all, [step.text]: result })); props.onUse("Managed Agents"); }} />
              )}
            </div>
          )}
          {approved && current === null && (
            <div role="status" className="bg-dawn rounded-2xl p-6 lg:col-start-2">
              <p className="font-heading text-3xl font-extrabold">Every step is done.</p>
              <p className="mt-2 text-lg text-on-dawn-soft">You started, and you finished. Well done.</p>
            </div>
          )}
          <div className="min-w-0 lg:col-start-1 lg:row-span-2 lg:row-start-1">
            <StepsCard
              key={`${target.key}-${plan.due_date}`}
              plan={plan}
              approved={approved}
              current={approved ? current ?? plan.steps.length + 1 : null}
              busy={busy}
              onApprove={() => { setApproved(true); setCurrent(plan.steps[0].n); window.scrollTo(0, 0); }}
              onDueDate={(date) => void makePlan(target, date)}
              onCalendar={() => void downloadCalendar()}
            />
          </div>
          {(canSwitch || moneyGoals.length > 0) && (
            <section aria-labelledby="also" className="lg:col-start-2">
              <h2 id="also" className="mb-3 text-2xl font-bold">Also on your list</h2>
              {choices}
            </section>
          )}
        </div>
      )}

      {(confirmed || !props.sample) && (
        <div className="flex flex-wrap items-center gap-x-6 border-t border-card-border pt-3">
          {confirmed && (
            <button type="button" className="link" onClick={() => { setConfirmed(false); setPlan(null); setTarget(null); setApproved(false); setCurrent(null); }}>
              Change my list
            </button>
          )}
          {!props.sample && (
            <>
              <button type="button" className="link" onClick={props.onForget}>Forget this plan</button>
              <span className="text-sm text-text-secondary">Your plan is kept in this browser only.</span>
            </>
          )}
        </div>
      )}
    </Page>
  );
}

const CHOICE = "card flex min-h-16 w-full flex-col justify-center px-5 py-3 text-left hover:border-highlight disabled:opacity-60";
