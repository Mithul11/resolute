import type { ReactNode } from "react";

// The one "Please confirm" card: anything read from speech or a document is shown
// here, editable, before it is used.
export function ConfirmCard(props: {
  id: string;
  title?: string;
  intro: ReactNode;
  children: ReactNode;
  confirmLabel?: string; // left out when another card's button confirms this one
  onConfirm?: () => void;
  disabled?: boolean;
  busy?: boolean;
}) {
  const id = `${props.id}-title`;
  return (
    <section
      aria-labelledby={id}
      className="rounded-2xl border border-card-border bg-card p-5 sm:p-7"
    >
      <h2 id={id} className="text-2xl font-bold">{props.title ?? "Please confirm"}</h2>
      <div className="mt-1 text-text-secondary">{props.intro}</div>
      <div className="mt-5 space-y-4">{props.children}</div>
      {props.confirmLabel && props.onConfirm && <button
        type="button"
        onClick={props.onConfirm}
        disabled={props.disabled || props.busy}
        className="mt-6 min-h-12 rounded-full bg-primary px-6 font-heading text-lg font-bold text-on-primary disabled:opacity-50"
      >
        {props.busy ? "Working…" : props.confirmLabel}
      </button>}
    </section>
  );
}
