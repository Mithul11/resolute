import home from "../samples/home.json";
import plan from "../samples/plan.json";

// What Resolute does, shown with a real recorded run, and labelled as one.
export function RecordedRun() {
  const said = home.mind_voice;
  const steps = plan.plan.steps;
  return (
    <figure className="hidden min-w-0 self-center tall:lg:block">
      <figcaption className="mb-3 text-on-dawn-soft">A real run, recorded on 26 December 2026</figcaption>
      <div className="rise space-y-3 text-text">
        <blockquote className="card ml-10 p-4 text-lg leading-snug [@media(max-height:740px)]:hidden">“{said.heard}”</blockquote>
        <ul className="grid grid-cols-2 gap-3">
          <li className="card p-3">
            <span className="block font-bold first-letter:uppercase">{said.items[0].text}</span>
            <span className="text-sm text-text-secondary">Task, due {said.items[0].due_words}</span>
          </li>
          <li className="card p-3">
            <span className="block font-bold">{said.items[1].text}</span>
            <span className="text-sm text-text-secondary">Money goal</span>
          </li>
        </ul>
        <div className="card mr-10 grid grid-cols-[auto_1fr] items-center gap-4 p-4">
          <span className="rounded-xl bg-primary px-3 py-2 text-center font-heading font-extrabold leading-none text-on-primary">
            <span className="block text-3xl">{steps[0].minutes}</span>min
          </span>
          <span>
            <span className="block text-sm text-text-secondary">First step of {steps.length}</span>
            <span className="font-bold leading-snug">{steps[0].text}</span>
          </span>
        </div>
      </div>
    </figure>
  );
}
