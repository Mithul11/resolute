// A free server sleeps when nobody visits and takes about a minute to wake. While it
// does, the app says so and waits, instead of showing an error.
import { useSyncExternalStore } from "react";

const SLOW_MS = 4_000; // a health check slower than this means the server is waking
const TRY_MS = 70_000; // one try may be held open until the server is up
const GIVE_UP_MS = 180_000;
const PAUSE_MS = 3_000;
const IDLE_MS = 10 * 60_000; // it can fall asleep after 15 minutes without visits

let waking = false;
let lastAnswer = 0;
let noServer = false; // the host itself says there is nothing at /api
let waiting: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

function setWaking(next: boolean) {
  if (waking === next) return;
  waking = next;
  listeners.forEach((tell) => tell());
}

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => { listeners.delete(tell); };
};

export function useWaking(): boolean {
  return useSyncExternalStore(subscribe, () => waking);
}

const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

async function healthy(): Promise<boolean> {
  try {
    const response = await fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout(TRY_MS) });
    noServer = response.status === 404;
    return response.ok && (await response.json()).ok === true; // the host's loading page isn't JSON
  } catch {
    return false;
  }
}

async function wait(): Promise<boolean> {
  const end = Date.now() + GIVE_UP_MS;
  const slow = setTimeout(() => setWaking(true), SLOW_MS);
  let missing = 0;
  try {
    while (Date.now() < end) {
      if (await healthy()) {
        lastAnswer = Date.now();
        return true;
      }
      missing = noServer ? missing + 1 : 0;
      if (missing >= 2) return false; // a sleeping server never answers "not found"
      if (!navigator.onLine) return false; // the visitor is offline, not the server
      setWaking(true);
      await pause(PAUSE_MS);
    }
    return false;
  } finally {
    clearTimeout(slow);
    setWaking(false);
  }
}

// True once the server answers. Calls made together share one wait.
export function untilAwake(): Promise<boolean> {
  waiting ??= wait().finally(() => { waiting = null; });
  return waiting;
}

// The host answered instead of the app: its loading page, or a gateway error.
function fromHost(response: Response): boolean {
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("application/json")) return false;
  return type.includes("text/html") || [502, 503, 504].includes(response.status);
}

const UNREACHABLE = "Resolute can't be reached. Check your connection and try again.";
const NO_SERVER = "This copy of Resolute isn't connected to its server, so only the sample works here.";
const unreachable = () => new Error(noServer ? NO_SERVER : UNREACHABLE);
const DROPPED = "That didn't go through, but Resolute is running now. Try again.";

// fetch for /api. A request is sent again only if that can't do the same work twice.
export async function reach(path: string, init?: RequestInit): Promise<Response> {
  if (Date.now() - lastAnswer > IDLE_MS && !(await untilAwake())) throw unreachable();
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(path, { credentials: "same-origin", ...init }).catch(() => null);
    if (response && !fromHost(response)) {
      lastAnswer = Date.now();
      return response;
    }
    if (!(await untilAwake())) throw unreachable();
    // A loading page or 503 means the app never got the request; otherwise it may have.
    const neverArrived = response !== null && (response.ok || response.status === 503);
    const repeatable = !init?.method || init.method === "GET";
    if (attempt >= 2 || !(neverArrived || repeatable)) throw new Error(DROPPED);
  }
}
