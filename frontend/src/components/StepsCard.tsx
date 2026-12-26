import { useState } from "react";
import type { PlanResult, StepType } from "../api";

export const TYPE_LABEL: Record<StepType, string> = {
  you_do_it: "You do it", research: "Look it up", reminder: "Reminder",
};

export function formatDay(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

// Says plainly how the steps were made and checked. Never hides a retry or a rescue.
function howText(plan: PlanResult): string {
  const first = plan.rejected[0]?.reason;
  switch (plan.how) {
    case "model": return "Code checked these steps, and they passed first time.";
    case "retry": return `Code sent the first plan back (${first}). The second one passed.`;
    case "rescue": return plan.forced
      ? "Rescue forced for the demo: Token Factory made these steps, and code checked them."
      : "Sarvam-105B's plans failed code's checks twice, so Token Factory made these. They passed.";
    case "template": return "The model's plans didn't pass code's checks, so these are simple fixed steps.";
  }
}

export function StepsCard(props: {
  plan: PlanResult;
  approved: boolean;
  current: number | null; // the step being worked on, once approved
  busy: boolean;
  onApprove: () => void;
  onDueDate: (date: string) => void;
  onCalendar: () => void;
}) {
  const { plan } = props;
  const [due, setDue] = useState(plan.due_date ?? "");

  return (
    <section aria-labelledby="plan-title" className="rounded-2xl border border-card-border bg-card p-5 sm:p-7">
      <h2 id="plan-title" className="text-2xl font-bold">{plan.task}</h2>
      <p className="mt-1 text-text-secondary">{howText(plan)}</p>

      <div className="mt-4 rounded-xl bg-page/50 p-4">
        {plan.due_date ? (
          <p>Due <span className="font-bold text-highlight">{formatDay(plan.due_date)}</span>
            {plan.due_date_source === "read from your words" && <span className="text-text-secondary"> (read from your words)</span>}</p>
        ) : <p>No due date yet.</p>}
        {plan.confirm_due_date && !props.approved && (
          <form className="mt-2 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (due) props.onDueDate(due); }}>
            <label className="block text-sm text-text-secondary" htmlFor="due-date">
              {plan.due_date ? "Is that right? Change it if not." : "Add one, and the steps are spread to fit it."}
              <input id="due-date" type="date" value={due} onChange={(e) => setDue(e.target.value)}
                className="mt-1 block rounded-lg border border-card-border bg-card px-3 py-2 text-base text-text [color-scheme:dark]" />
            </label>
            <button type="submit" disabled={!due || due === plan.due_date || props.busy}
              className="min-h-11 rounded-full border-2 border-text px-4 font-heading font-bold disabled:opacity-40">
              {props.busy ? "Re-planning…" : "Use this date"}
            </button>
          </form>
        )}
        {plan.fits === false && plan.note && <p className="mt-2 text-highlight">{plan.note}</p>}
      </div>

      <ol className="mt-5 space-y-3">
        {plan.steps.map((step) => {
          const now = props.current === step.n;
          const done = props.current !== null && step.n < props.current;
          return (
            <li key={step.n} aria-current={now ? "step" : undefined}
              className={`grid grid-cols-[2.25rem_1fr] gap-3 rounded-xl p-3 ${now ? "bg-page ring-2 ring-highlight" : ""}`}>
              <span aria-hidden="true" className={`grid size-9 place-items-center rounded-full font-heading font-bold ${done ? "bg-verified text-on-primary" : "border border-card-border"}`}>
                {done ? "✓" : step.n}
              </span>
              <div>
                <p className={done ? "text-text-secondary line-through" : ""}>
                  <span className="sr-only">{done ? "Done: " : now ? "Now: " : ""}</span>{step.text}
                </p>
                <p className="mt-0.5 flex flex-wrap gap-x-4 text-sm text-text-secondary">
                  <span>{step.minutes} min</span><span>{TYPE_LABEL[step.type]}</span><span>{formatDay(step.day)}</span>
                </p>
              </div>
            </li>
          );
        })}
      </ol>
      <p className="mt-3 text-sm text-text-secondary">{plan.total_minutes} minutes in all.</p>

      <div className="mt-5 flex flex-wrap items-center gap-4">
        {!props.approved && (
          <button type="button" onClick={props.onApprove} disabled={props.busy}
            className="min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50">
            Start this plan
          </button>
        )}
        {props.approved && (
          <button type="button" onClick={props.onCalendar}
            className="underline decoration-highlight decoration-2 underline-offset-4">
            Add the steps to my calendar
          </button>
        )}
      </div>
      {!props.approved && <p className="mt-2 text-sm text-text-secondary">Nothing starts until you press it.</p>}
    </section>
  );
}
