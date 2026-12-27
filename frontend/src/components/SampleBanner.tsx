export function SampleBanner({ onLeave }: { onLeave: () => void }) {
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-4 bg-soft px-4 text-sm sm:px-8">
      <span className="py-2">
        <span className="font-bold text-highlight">Sample data.</span> You're looking at a real run recorded on
        26 December 2026, not your own.
      </span>
      <button type="button" onClick={onLeave} className="link">Start your own</button>
    </div>
  );
}
