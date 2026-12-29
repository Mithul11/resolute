// The current plan and the last money run, kept in this browser only, so a reload or a
// closed tab doesn't lose them. Nothing here is sent anywhere. "Forget this plan" removes it.
import type { Kind, PlanRequest, PlanResult, Research } from "./api";
import type { Run } from "./run";

export interface Row { id: string; text: string; due_words: string | null; kind: Kind | null; sure: number | null }
export interface Target { key: string; label: string; request: PlanRequest }
export interface PlanState {
  rows: Row[];
  title: string;
  due: string;
  confirmed: boolean;
  target: Target | null;
  plan: PlanResult | null;
  approved: boolean;
  current: number | null;
  finished: string[]; // keys of the tasks whose steps are all done
  found?: Record<string, Research>; // what the look-up found, by step text
}
interface Saved { version: 1; run: Run; state: PlanState | null }

const PLAN = "resolute-plan";
const MONEY = "resolute-money-run";

// Storage can be full or blocked. The app still works; it only forgets.
function attempt<T>(work: () => T): T | null {
  try { return work(); } catch { return null; }
}

export function loadPlan(): Saved | null {
  const saved = attempt(() => JSON.parse(localStorage.getItem(PLAN) ?? "null") as Saved | null);
  return saved?.version === 1 && saved.run ? saved : null;
}
export const savePlan = (run: Run, state: PlanState | null) =>
  void attempt(() => localStorage.setItem(PLAN, JSON.stringify({ version: 1, run, state } satisfies Saved)));
export const forgetPlan = () => void attempt(() => localStorage.removeItem(PLAN));

export const lastMoneyRun = () => attempt(() => localStorage.getItem(MONEY));
export const keepMoneyRun = (id: string) => void attempt(() => localStorage.setItem(MONEY, id));
export const forgetMoneyRun = () => void attempt(() => localStorage.removeItem(MONEY));
