// What this run really used. Only names of calls that were made appear here.
export function BuiltWith({ used }: { used: string[] }) {
  if (used.length === 0) return null;
  return (
    <aside aria-labelledby="built-with" className="flex flex-wrap items-center gap-2 text-sm">
      <h2 id="built-with" className="font-body text-sm text-text-secondary">Built with Sarvam</h2>
      <ul className="flex flex-wrap gap-2">
        {used.map((name) => <li key={name} className="rounded-md bg-soft px-2 py-0.5 font-bold text-highlight">{name}</li>)}
      </ul>
    </aside>
  );
}
