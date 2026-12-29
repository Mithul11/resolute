// The only place the frontend talks to the backend. Keys never reach the browser:
// every Sarvam call is made by the server.

import { reach } from "./waking";

export type Kind = "task" | "money_goal" | "thought";

export interface Features {
  features: Record<string, boolean>;
  prism_threshold: number;
  notes_privacy: string;
}

export interface MindItem { id: string; text: string; due_words: string | null }
export interface MindResult {
  source: "voice" | "text";
  heard: string | null;
  language: string | null;
  items: MindItem[];
  note: string | null;
  seconds: number | null;
}

export interface SortedItem {
  id: string;
  text: string;
  kind: Kind | null;
  suggested: Kind | null;
  probability: number | null;
  needs_you: boolean;
}
export interface SortResult { items: SortedItem[]; threshold: number; note: string | null }

export interface TaskSheet {
  title: string | null;
  due_date_printed: string | null;
  due_date: string | null;
  required_items: string[];
  notes: string[];
  seconds: number;
}

export type StepType = "you_do_it" | "research" | "reminder";
export interface PlanStep { n: number; text: string; minutes: number; type: StepType; day: string }
export interface PlanResult {
  task: string;
  due_date: string | null;
  steps: PlanStep[];
  how: "model" | "retry" | "rescue" | "template";
  fits: boolean | null;
  total_minutes: number;
  forced: boolean;
  rejected: { attempt: number; reason: string }[];
  note: string | null;
  due_date_source: string | null;
  confirm_due_date: boolean;
}
export interface PlanRequest { task: string; due_words?: string | null; due_date?: string | null; required_items?: string[] }

export interface SmallStep { text: string; minutes: number; type: StepType }
export type CheckinResult =
  | { status: "done"; all_done: boolean; next: (PlanStep & { n: number }) | null }
  | { status: "stuck"; current: number; step: SmallStep; how: "model" | "retry" | "template" };

export interface Research {
  notes: { text: string; url: string; site: string; title: string }[];
  dropped: number;
  searches: string[];
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await reach(path, init);
  } catch (e) {
    throw new ApiError((e as Error).message, 0);
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const message =
      (body && typeof body.error === "string" && body.error) ||
      (body && Array.isArray(body.detail) && "Some of what you sent isn't in the right shape.") ||
      `Something went wrong (${response.status}). Try again.`;
    throw new ApiError(message, response.status);
  }
  return body as T;
}

export const json = (data: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

export const form = (fields: Record<string, string | Blob>, filename?: string): RequestInit => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value instanceof Blob) data.append(key, value, filename ?? key);
    else data.append(key, value);
  }
  return { method: "POST", body: data };
};

// A file rather than JSON; `failed` is shown if the server gave no reason.
async function file(path: string, init: RequestInit | undefined, failed: string): Promise<Blob> {
  let response: Response;
  try {
    response = await reach(path, init);
  } catch (e) {
    throw new ApiError((e as Error).message, 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(body?.error ?? `${failed} (${response.status}).`, response.status);
  }
  return response.blob();
}

// The run's saved summary, read aloud. Only the run's id is sent.
export const audioOf = (runId: string) =>
  file(`/api/goals/${runId}/listen`, undefined, "The audio couldn't be made");

export const api = {
  features: () => call<Features>("/api/features"),
  mindFromVoice: (wav: Blob) => call<MindResult>("/api/mind", form({ audio: wav }, "mind.wav")),
  mindFromText: (text: string) => call<MindResult>("/api/mind", form({ text })),
  sort: (items: MindItem[], context: string | null) =>
    call<SortResult>("/api/sort", json({ items, context })),
  taskSheet: (file: File) => call<TaskSheet>("/api/tasksheet", form({ file }, file.name)),
  plan: (request: PlanRequest) => call<PlanResult>("/api/plan", json(request)),
  checkin: (task: string, steps: PlanStep[], current: number, status: "done" | "stuck", reason?: string) =>
    call<CheckinResult>("/api/checkin", json({
      task, current, status, reason: reason || null,
      steps: steps.map(({ text, minutes }) => ({ text, minutes })),
    })),
  research: (task: string, step: string) => call<Research>("/api/research", json({ task, step })),
  hear: (wav: Blob) =>
    call<{ heard: string; language: string | null }>("/api/checkin/hear", form({ audio: wav }, "stuck.wav")),
  calendar: (task: string, steps: PlanStep[], due: string | null) =>
    file("/api/plan/calendar", json({ task, steps, due_date: due }), "The calendar file couldn't be made"),
};
