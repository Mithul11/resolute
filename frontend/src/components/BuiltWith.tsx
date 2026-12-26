// What this run really used. Only names of calls that were made appear here.
export function BuiltWith({ used }: { used: string[] }) {
  if (used.length === 0) return null;
  return (
    <aside aria-label="Built with Sarvam" className="text-sm text-text-secondary">
      <h2 className="font-heading text-base font-bold text-text">Built with Sarvam</h2>
      <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {used.map((name) => <li key={name}>{name}</li>)}
      </ul>
    </aside>
  );
}
