export function SampleBanner({ onLeave }: { onLeave: () => void }) {
  return (
    <div role="status" className="border-b border-highlight bg-page px-4 py-2 text-sm sm:px-8">
      <span className="font-bold text-highlight">Sample data.</span>{" "}
      <span className="text-text-secondary">
        You're looking at a real run recorded on 26 December 2026, not your own.
      </span>{" "}
      <button type="button" onClick={onLeave} className="underline underline-offset-4">
        Start your own
      </button>
    </div>
  );
}
