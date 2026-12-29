import type { ReactNode } from "react";

export type Screen = "home" | "plan" | "money";

// The frame around every screen: the same header, the same width, and where you are.
export function Shell(props: { screen: Screen; hasPlan: boolean; money: boolean; onGo: (to: Screen) => void; children: ReactNode }) {
  const tabs: [Screen, string][] = [
    ["home", "Home"],
    ...(props.hasPlan ? [["plan", "My plan"] as [Screen, string]] : []),
    ...(props.money ? [["money", "Money"] as [Screen, string]] : []),
  ];
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="on-header sticky top-0 z-10 bg-night text-on-dawn">
        <div className="mx-auto flex h-14 w-full max-w-[92rem] items-center justify-between gap-2 px-4 sm:px-8">
          <button type="button" onClick={() => props.onGo("home")} className="flex min-h-11 items-center gap-2 font-heading text-2xl font-extrabold">
            <Mark />
            <span className="max-[21rem]:sr-only">Resolute</span>
          </button>
          <nav aria-label="Main" className="flex sm:gap-2">
            {tabs.map(([to, label]) => (
              <button key={to} type="button" onClick={() => props.onGo(to)} aria-current={props.screen === to ? "page" : undefined}
                className="min-h-11 rounded-lg px-2.5 font-bold text-on-dawn-soft hover:text-on-dawn aria-[current=page]:bg-on-dawn/15 aria-[current=page]:text-on-dawn sm:px-4">
                {label}
              </button>
            ))}
          </nav>
        </div>
      </header>
      {props.children}
    </div>
  );
}

// A sun coming up over a line: the next small start.
function Mark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 28 28" className="size-7">
      <rect width="28" height="28" rx="8" className="fill-highlight" />
      <path d="M7 18a7 7 0 0 1 14 0z" className="fill-primary" />
      <path d="M5 20.5h18" strokeWidth="2" strokeLinecap="round" className="stroke-on-highlight" />
    </svg>
  );
}

// The night band with the title, then the cards. Shared by Plan and Money.
export function Page({ title, now, steps, aside, children }: {
  title: string; steps?: string[]; now?: number; aside?: ReactNode; children: ReactNode;
}) {
  return (
    <main id="main" tabIndex={-1} className="flex-1 outline-none">
      <div className="on-night">
        <div className="mx-auto flex w-full max-w-[92rem] flex-wrap items-end justify-between gap-x-8 gap-y-4 px-4 pb-20 pt-6 sm:px-8 sm:pt-10">
          <div className="min-w-0">
            <h1 className="break-words text-4xl font-extrabold tracking-tight sm:text-6xl">{title}</h1>
            {steps && <div className="mt-4"><Steps names={steps} now={now ?? 0} /></div>}
          </div>
          {aside}
        </div>
      </div>
      <div className="mx-auto -mt-12 w-full max-w-[92rem] space-y-6 px-4 pb-16 sm:px-8">{children}</div>
    </main>
  );
}

// Where the visitor is in a short sequence. The words carry it, not only the colour.
export function Steps({ names, now }: { names: string[]; now: number }) {
  return (
    <ol aria-label="Progress" className="flex flex-wrap gap-x-5 gap-y-2">
      {names.map((name, n) => (
        <li key={name} aria-current={n === now ? "step" : undefined}
          className={`flex items-center gap-2 ${n === now ? "font-bold text-on-dawn" : "text-on-dawn-soft"}`}>
          <span aria-hidden="true" className={`grid size-6 place-items-center rounded-md text-sm font-bold ${
            n < now ? "bg-verified-soft text-verified" : n === now ? "bg-primary text-on-primary" : "bg-on-dawn/15"}`}>
            {n < now ? "✓" : n + 1}
          </span>
          {name}{n < now && <span className="sr-only"> (done)</span>}
        </li>
      ))}
    </ol>
  );
}

export function Problem({ title = "Couldn't do that.", children }: { title?: string; children: ReactNode }) {
  return (
    <div role="alert" className="rounded-xl border border-failed bg-failed-soft p-4">
      <span className="font-bold text-failed"><span aria-hidden="true">✕ </span>{title} </span>{children}
    </div>
  );
}
