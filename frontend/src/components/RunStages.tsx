import type { RunEvent, RunTask, RunView } from "../money";

type State = "waiting" | "working" | "asking" | "done" | "checked" | "failed" | "yours" | "off";
interface Stage { key: string; name: string; detail: string; state: State }

const TOOL: Record<string, string> = {
  analyze_spending: "Read your statement", search_prices: "Find live prices",
  compare_futures: "Compare three futures", create_reminders: "Make reminders",
};
const CHIP: Record<State, [string, string, string]> = {
  waiting: ["•", "Waiting", "bg-soft text-text-secondary"],
  working: ["", "Working", "bg-soft text-highlight"],
  asking: ["?", "Needs you", "bg-primary text-on-primary"],
  done: ["✓", "Done", "bg-verified-soft text-verified"],
  checked: ["✓", "Checked", "bg-verified-soft text-verified"],
  failed: ["✕", "Failed", "bg-failed-soft text-failed"],
  yours: ["•", "Your price", "bg-soft text-highlight"],
  off: ["•", "Not run", "bg-soft text-text-secondary"],
};

type Planned = Pick<RunTask, "id" | "title"> & { tool?: string };

// The run as stages, read only from its saved events and state. Nothing here is guessed.
function stagesOf(view: RunView | null, events: RunEvent[]): Stage[] {
  const has = (type: string) => events.some((e) => e.type === type);
  const ended = view !== null && !["running", "awaiting_approval"].includes(view.status);
  const planned = (events.find((e) => e.type === "plan_ready")?.data.tasks ?? []) as Planned[];
  const idle: State = ended ? "off" : "waiting";
  const asking = view?.awaiting && !view.busy ? view.awaiting.kind : null;

  const stages: Stage[] = [
    { key: "goal", name: "Understand your goal", detail: "", state: has("goal_understood") ? "done" : ended ? "failed" : "working" },
    { key: "plan", name: "Make a plan",
      detail: planned.length ? `${planned.length} tasks, checked by code` : "",
      state: asking === "plan" ? "asking" : planned.length ? "checked" : has("goal_understood") ? (ended ? "off" : "working") : idle },
  ];
  for (const task of planned) {
    const mine = events.filter((e) => e.data.task === task.id);
    const last = mine.filter((e) => ["task_started", "task_retry", "task_verified", "task_failed", "price_entered", "continued_without_prices"].includes(e.type)).at(-1);
    const checks = mine.filter((e) => e.type === "check_passed").at(-1)?.data.checks as unknown[] | undefined;
    const status = view?.tasks.find((t) => t.id === task.id)?.status;
    const state: State =
      status === "entered_by_you" ? "yours"
        : asking === "price" && task.tool === "search_prices" ? "asking"
        : asking === "release" && task.tool === "create_reminders" ? "asking"
        : last?.type === "task_verified" || status === "verified" ? "checked"
        : last?.type === "task_failed" ? "failed"
        : last && !ended ? "working" : idle;
    stages.push({ key: task.id, name: TOOL[task.tool ?? ""] ?? task.title, state,
      detail: checks ? `${checks.length} checks passed` : last?.type === "task_retry" ? "Trying again" : "" });
  }
  if (planned.length) {
    const wrote = has("run_finished") && view?.status === "done";
    const ready = stages.slice(2).every((s) => ["checked", "yours", "failed"].includes(s.state));
    stages.push({ key: "summary", name: "Write it up", detail: wrote ? "Every number put in by code" : "",
      state: wrote ? "done" : ended ? "off" : ready && !asking ? "working" : "waiting" });
  }
  return stages;
}

export function RunStages({ view, events, now }: { view: RunView | null; events: RunEvent[]; now: string }) {
  return (
    <section aria-label="Live progress" className="bg-dawn rounded-2xl p-4 sm:p-6">
      <p aria-live="polite" className="min-h-6 font-bold">{now}</p>
      <ol className="rise mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {stagesOf(view, events).map((s) => {
          const [icon, word, tone] = CHIP[s.state];
          return (
            <li key={s.key} className={`card flex items-center justify-between gap-3 p-3 text-text sm:items-start sm:p-4 lg:min-h-28 lg:flex-col ${s.state === "asking" ? "ring-3 ring-primary" : ""}`}>
              <span className="min-w-0">
                <span className="block font-heading text-lg font-bold leading-tight">{s.name}</span>
                {s.detail && <span className="block text-sm text-text-secondary">{s.detail}</span>}
              </span>
              <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-0.5 text-sm font-bold ${tone}`}>
                {s.state === "working"
                  ? <span aria-hidden="true" className="spin size-3 rounded-full border-2 border-highlight border-t-transparent" />
                  : <span aria-hidden="true">{icon}</span>}
                {word}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
