import { useState } from "react";
import { api, ApiError, type Features, type Kind, type PlanRequest, type PlanResult } from "../api";
import { BuiltWith } from "../components/BuiltWith";
import { CheckIn } from "../components/CheckIn";
import { ConfirmCard } from "../components/ConfirmCard";
import { StepsCard } from "../components/StepsCard";
import type { Run } from "../run";
import planSample from "../samples/plan.json";
import sheetSample from "../samples/tasksheet.json";

const KINDS: [Kind, string][] = [["task", "Task"], ["money_goal", "Money goal"], ["thought", "Just a thought"]];

interface Row { id: string; text: string; due_words: string | null; kind: Kind | null; sure: number | null }
interface Target { key: string; label: string; request: PlanRequest }

export function Plan(props: {
  run: Run; features: Features | null; sample: boolean; onBack: () => void; onUse: (product: string) => void;
  onMoney: (goal: string) => void;
}) {
  const { run } = props;
  const sorted = new Map(run.sort?.items.map((s) => [s.id, s]) ?? []);
  const [rows, setRows] = useState<Row[]>(() =>
    (run.mind?.items ?? []).map((i) => {
      const s = sorted.get(i.id);
      return { ...i, kind: s?.kind ?? null, sure: s?.kind ? s.probability : null };
    }),
  );
  const [title, setTitle] = useState(run.sheet?.title ?? "");
  const [due, setDue] = useState(run.sheet?.due_date ?? "");
  const [confirmed, setConfirmed] = useState(false);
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
  const [target, setTarget] = useState<Target | null>(null);
  const [plan, setPlan] = useState<PlanResult | null>(null);
  const [approved, setApproved] = useState(false);
  const [current, setCurrent] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function makePlan(t: Target, dueDate?: string) {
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

  return (
    <div className="min-h-dvh">
      <header className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-4 px-5 pt-5 sm:px-8">
        <button type="button" onClick={props.onBack} className="font-heading text-2xl font-extrabold">Resolute</button>
        <BuiltWith used={run.used} />
      </header>
      <main id="main" tabIndex={-1} className="outline-none mx-auto max-w-3xl space-y-8 px-5 pb-16 pt-8 sm:px-8">
        {!confirmed && run.mind && (
          <ConfirmCard
            id="list"
            intro={run.mind.heard ? <>We heard: <q className="text-text">{run.mind.heard}</q></> : "Here is your list. Check each item."}
            confirmLabel={confirmed ? "Confirmed" : "This is right"}
            disabled={!listReady || !sheetReady || confirmed}
            onConfirm={confirm}
          >
            {run.mind.note && <p className="text-highlight">{run.mind.note}</p>}
            {rows.map((row, n) => (
              <fieldset key={row.id} disabled={confirmed} className="rounded-xl bg-page/50 p-4">
                <legend className="sr-only">Item {n + 1}</legend>
                <label className="block text-sm text-text-secondary" htmlFor={`item-${row.id}`}>What it is</label>
                <textarea
                  id={`item-${row.id}`}
                  value={row.text}
                  onChange={(e) => update(row.id, { text: e.target.value })}
                  maxLength={200}
                  rows={1}
                  className="mt-1 block w-full resize-none rounded-lg border border-card-border bg-card px-3 py-2 text-lg field-sizing-content"
                />
                {row.due_words && <p className="mt-1 text-sm text-text-secondary">Due: <span className="text-highlight">{row.due_words}</span></p>}
                <div role="radiogroup" aria-label={`Kind of item ${n + 1}`} className="mt-3 flex flex-wrap gap-2">
                  {KINDS.map(([kind, label]) => (
                    <label key={kind} className="cursor-pointer rounded-full border border-card-border px-3 py-1.5 has-checked:border-highlight has-checked:bg-highlight has-checked:text-on-primary has-focus-visible:outline-3 has-focus-visible:outline-highlight">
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
          </ConfirmCard>
        )}

        {!confirmed && run.sheet && (
          <ConfirmCard
            id="sheet"
            title={run.mind ? "Your task sheet" : "Please confirm"}
            intro={run.mind ? "Read from your task sheet. Check the title and the date; the button above confirms both."
              : "Read from your task sheet. Check the title and the date."}
            confirmLabel={run.mind ? undefined : confirmed ? "Confirmed" : "This is right"}
            disabled={!sheetReady || confirmed}
            onConfirm={run.mind ? undefined : confirm}
          >
            <label className="block" htmlFor="sheet-title">
              <span className="text-sm text-text-secondary">Title</span>
              <input id="sheet-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200}
                disabled={confirmed} className="mt-1 w-full rounded-lg border border-card-border bg-card px-3 py-2 text-lg" />
            </label>
            <label className="block" htmlFor="sheet-due">
              <span className="text-sm text-text-secondary">
                Due date{run.sheet.due_date_printed && <> (the sheet says <q className="text-text">{run.sheet.due_date_printed}</q>)</>}
              </span>
              <input id="sheet-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} disabled={confirmed}
                className="mt-1 block rounded-lg border border-card-border bg-card px-3 py-2 text-lg [color-scheme:dark]" />
            </label>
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

        {confirmed && (
          <p className="text-text-secondary">
            <span className="text-verified" aria-hidden="true">✓ </span>{run.mind ? "Your list is confirmed." : "Your task sheet is confirmed."}{" "}
            <button type="button" onClick={() => { setConfirmed(false); setPlan(null); setTarget(null); }}
              className="underline underline-offset-4">Change it</button>
          </p>
        )}

        {confirmed && targets.length === 0 && moneyGoals.length === 0 && (
          <p className="rounded-xl bg-card p-4">
            {on("task_plan") ? "There's no task here to plan. Go back and say or type one." : "Planning is turned off right now."}
          </p>
        )}

        {confirmed && targets.length > 1 && !approved && (
          <section aria-labelledby="choose-title">
            <h2 id="choose-title" className="text-2xl font-bold">Which one first?</h2>
            <div className="mt-3 flex flex-wrap gap-3">
              {targets.map((t) => (
                <button key={t.key} type="button" onClick={() => void makePlan(t)} disabled={busy}
                  aria-pressed={target?.key === t.key}
                  className="min-h-11 rounded-full border-2 border-text px-4 text-left font-bold aria-pressed:border-highlight aria-pressed:text-highlight disabled:opacity-50">
                  {t.label}
                </button>
              ))}
            </div>
          </section>
        )}

        {busy && !plan && <p role="status" className="text-lg">Making a plan with a small first step…</p>}

        {plan && target && (
          <StepsCard
            key={`${target.key}-${plan.due_date}`}
            plan={plan}
            approved={approved}
            current={approved ? current ?? plan.steps.length + 1 : null}
            busy={busy}
            onApprove={() => { setApproved(true); setCurrent(plan.steps[0].n); }}
            onDueDate={(date) => void makePlan(target, date)}
            onCalendar={() => void downloadCalendar()}
          />
        )}

        {plan && approved && current !== null && on("check_in") && (
          <CheckIn key={current} task={plan.task} steps={plan.steps} current={current} sample={props.sample}
            onCurrent={setCurrent} onUse={props.onUse} />
        )}

        {plan && approved && current === null && (
          <p role="status" className="rounded-2xl border-2 border-verified bg-card p-5 text-xl">
            <span className="text-verified" aria-hidden="true">✓ </span>Every step is done. Well done.
          </p>
        )}

        {confirmed && moneyGoals.length > 0 && (
          <section aria-labelledby="money-title">
            <h2 id="money-title" className="text-2xl font-bold">And your money goal</h2>
            <div className="mt-3 flex flex-wrap gap-3">
              {moneyGoals.map((text) => (
                <button key={text} type="button" onClick={() => props.onMoney(text)}
                  className="min-h-11 rounded-full border-2 border-text px-4 text-left font-bold">
                  Plan how to pay for: {text}
                </button>
              ))}
            </div>
          </section>
        )}

        {error && (
          <p role="alert" className="rounded-xl border border-failed bg-card p-3">
            <span className="font-bold text-failed">Couldn't do that. </span>{error}
          </p>
        )}
      </main>
    </div>
  );
}
