// The money run: what the API returns, and a hook that follows a run live.
// Amounts arrive as exact text. The browser only formats them; it never calculates.
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, call, form, json } from "./api";
import { untilAwake } from "./waking";

export interface Preview {
  transactions: number;
  months: string[]; // the whole months it covers, as YYYY-MM
  monthly_income: string;
  monthly_spend: string;
  monthly_surplus: string;
  cuts: { category: string; monthly: string; max_cut: string }[];
  subscriptions: { merchant: string; monthly: string }[];
}

export interface Approval {
  kind: "plan";
  goal: string;
  made_by: string;
  tasks: { id: string; title: string }[];
  values: { name: string; shown: string; source: string }[];
}
export interface Release { kind: "release"; filename: string; preview: string }
export interface PriceQuestion { kind: "price"; reason: string; again: boolean; item: string | null }

export interface RunTask {
  id: string;
  title: string;
  status: string;
  error: string | null;
  checks: { name: string; passed: boolean; detail: string }[];
}

export interface Futures {
  price: string;
  remaining: string;
  change_nothing: { monthly: string; months: number | null };
  cut_spending: { monthly: string; months: number | null; total_cut: string };
  emi: {
    annual_rate_percent: string; tenure_months: number; emi: string;
    total_paid: string; extra_interest: string; fits_in_surplus: boolean;
  };
  warnings: string[];
  notes: string[];
}

export interface Waiting {
  options: {
    delay_months: number; start_now_finish: string; start_later_finish: string;
    avoidable_spending: string | null; assumption: string;
  }[];
}

export interface Offer {
  name: string; price: string; budget: string; shop: string; url: string;
  source: "shop" | "article"; page_date: string | null;
}
export type Prices =
  | { status: "verified"; query: string; checked_at: string; shown: Offer[]; found: number; left_out: number }
  | { status: "entered_by_you"; price: string; reason: string | null }
  | { status: "no_live_prices"; note: string | null; reason: string | null };

export interface RunView {
  id: string;
  goal: string;
  status: string; // running, awaiting_approval, or how it ended
  busy: boolean;
  awaiting: Approval | Release | PriceQuestion | null;
  tasks: RunTask[];
  result: {
    futures?: Futures;
    waiting?: Waiting | null;
    prices?: Prices;
    reminders?: { file: string | null };
  };
  message: string | null;
  summary: { text: string; language: string; machine_translated?: boolean; english?: string } | null;
}

export interface RunEvent { id?: string; type: string; data: Record<string, unknown> }
export interface SavedRun { label: string; saved_at: string; view: RunView; events: RunEvent[] }

export type Reply = { approve: boolean } | { price: string };

export const moneyApi = {
  sample: () => call<Preview>("/api/sample"),
  statement: (file: File) => call<Preview>("/api/statements", form({ file }, file.name)),
  // No file means the sample statement.
  start: (goal: string, cuts: Record<string, number>, unused: string[], file: File | null) =>
    call<{ id: string }>("/api/goals", form({
      goal, cuts: JSON.stringify(cuts), unused: unused.join(","),
      ...(file ? { file } : { use_sample: "true" }),
    }, file?.name)),
  reply: (id: string, answer: Reply) => call<{ ok: true }>(`/api/goals/${id}/reply`, json(answer)),
  savedRun: () => call<SavedRun>("/api/saved-run"),
};

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 0, maximumFractionDigits: 2,
});
export function inr(amount: string): string {
  return rupees.format(Number(amount)).replace(/\.(\d)$/, ".$10"); // ₹10.5 reads as ₹10.50
}

export function months(n: number | null): string {
  return n === null ? "Not reachable" : n === 1 ? "1 month" : `${n} months`;
}

export function monthYear(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}

export const isFinished = (view: RunView) => !["running", "awaiting_approval"].includes(view.status);

const POLL_MS = 4_000;
const REOPEN_MS = 2_000;

// Follows one run: its events as they are saved, and its state. After a dropped
// connection or a server restart the stream is opened again and replays what was missed.
export function useRun(id: string) {
  const [view, setView] = useState<RunView | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const latest = useRef<RunView | null>(null);

  // False when there is no such run.
  const refresh = useCallback(async (): Promise<boolean> => {
    try {
      latest.current = await call<RunView>(`/api/goals/${id}`);
      setView(latest.current);
      setError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        setMissing(true);
        return false;
      }
      setError((e as Error).message);
    }
    return true;
  }, [id]);

  useEffect(() => {
    let source: EventSource | null = null;
    let stopped = false;
    let reopen: number | undefined;
    const seen = new Set<string>();
    setEvents([]);

    const open = () => {
      if (stopped) return;
      source = new EventSource(`/api/goals/${id}/events`);
      source.onmessage = (message: MessageEvent<string>) => {
        if (seen.has(message.lastEventId)) return;
        seen.add(message.lastEventId);
        const event = JSON.parse(message.data) as RunEvent;
        setEvents((all) => [...all, { ...event, id: message.lastEventId }]);
      };
      source.addEventListener("waiting", () => void refresh());
      source.addEventListener("end", () => { source?.close(); void refresh(); });
      source.onerror = () => {
        if (source?.readyState !== EventSource.CLOSED || stopped) return; // else the browser reconnects itself
        reopen = window.setTimeout(async () => { if (await untilAwake() && await refresh()) open(); }, REOPEN_MS);
      };
    };

    void refresh().then((exists) => { if (exists) open(); });
    // If a proxy holds the stream back, the state still arrives this way.
    let polling = false;
    const poll = window.setInterval(async () => {
      const now = latest.current;
      if (polling || !now || isFinished(now) || (now.awaiting && !now.busy)) return;
      polling = true;
      await refresh();
      polling = false;
    }, POLL_MS);
    return () => {
      stopped = true;
      source?.close();
      window.clearTimeout(reopen);
      window.clearInterval(poll);
    };
  }, [id, refresh]);

  const reply = async (answer: Reply) => {
    await moneyApi.reply(id, answer);
    if (latest.current) latest.current = { ...latest.current, busy: true, awaiting: null };
    setView(latest.current);
  };

  return { view, events, error, missing, reply };
}
