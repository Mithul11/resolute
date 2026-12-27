import { useEffect, useState } from "react";
import { api, type Features } from "./api";
import { SampleBanner } from "./components/SampleBanner";
import { type Screen, Shell } from "./components/Shell";
import { type Run, sampleRun } from "./run";
import { forgetPlan, keepMoneyRun, loadPlan, savePlan } from "./saved";
import { Home } from "./screens/Home";
import { Money } from "./screens/Money";
import { Plan } from "./screens/Plan";
import homeSample from "./samples/home.json";
import { useWaking } from "./waking";

function screenFromHash(): Screen {
  const name = window.location.hash.split("/")[1];
  return name === "plan" || name === "money" ? name : "home";
}

// The money run's id is in the address (#/money/<id>), so a reload comes back to it.
const runFromHash = () => /^#\/money\/([0-9a-f-]{36})$/.exec(window.location.hash)?.[1] ?? null;
const NOTHING: Run = { used: [] };
const savedRun = () => loadPlan()?.run ?? NOTHING;

export function App() {
  const waking = useWaking();
  const [screen, setScreen] = useState<Screen>(screenFromHash);
  const [runId, setRunId] = useState<string | null>(runFromHash);
  const [goal, setGoal] = useState("");
  const [features, setFeatures] = useState<Features | null>(null);
  const [featuresError, setFeaturesError] = useState<string | null>(null);
  const [sample, setSample] = useState(false);
  const [run, setRun] = useState<Run>(savedRun);

  useEffect(() => {
    api.features().then(setFeatures, (e: Error) => setFeaturesError(e.message));
  }, []);
  useEffect(() => {
    const onHash = () => { setScreen(screenFromHash()); setRunId(runFromHash()); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const hasRun = Boolean(run.mind || run.sheet);
  useEffect(() => {
    if (screen === "plan" && !hasRun) history.replaceState(null, "", "#/");
  }, [screen, hasRun]);

  // Sample mode belongs to the Plan screen. Anywhere else, the visitor's own plan is back.
  useEffect(() => {
    if (screen !== "plan" && sample) { setSample(false); setRun(savedRun()); }
  }, [screen, sample]);

  const go = (to: Screen) => {
    window.location.hash = to === "home" ? "#/" : `#/${to}`;
    setScreen(to);
    setRunId(null);
    window.scrollTo(0, 0);
  };
  const openMoney = (text: string) => { setGoal(text); go("money"); };
  const showRun = (id: string) => {
    keepMoneyRun(id);
    window.location.hash = `#/money/${id}`;
    setRunId(id);
    window.scrollTo(0, 0);
  };
  // Sample mode still uses the live flags when they loaded; otherwise those recorded with the sample.
  const shown: Features | null = sample && !features
    ? { ...homeSample.features, notes_privacy: "" }
    : features;
  const at: Screen = screen === "plan" && !hasRun ? "home" : screen;
  const under = sample ? null : loadPlan()?.state;
  const resume = under?.plan && under.approved && under.current !== null ? under.plan.task : null;

  return (
    <>
      <a
        href="#main"
        onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-20 focus:bg-card focus:px-3 focus:py-2">
        Skip to the main content
      </a>
      <div role="status">
        {waking && (
          <p className="bg-highlight px-4 py-2 text-on-highlight sm:px-8">
            <span aria-hidden="true">⏳ </span>Starting up, this can take a minute.
          </p>
        )}
      </div>
      {sample && <SampleBanner onLeave={() => go("home")} />}
      <Shell screen={at} hasPlan={hasRun} money={shown?.features.money === true} onGo={(to) => { if (to === "money") setGoal(""); go(to); }}>
        {at === "plan" ? (
          <Plan key={sample ? "sample" : "own"} run={run} features={shown} sample={sample}
            onMoney={openMoney}
            onForget={() => { forgetPlan(); setRun(NOTHING); go("home"); }}
            onUse={(product) => setRun((r) => (r.used.includes(product) ? r : { ...r, used: [...r.used, product] }))} />
        ) : at === "money" ? (
          <Money goal={goal} runId={runId} onRun={showRun} onAgain={openMoney} />
        ) : (
          <Home
            onMoney={() => openMoney("")}
            features={shown}
            featuresError={featuresError}
            resume={resume}
            onResume={() => go("plan")}
            onRun={(next) => { savePlan(next, null); setRun(next); go("plan"); }}
            onTrySample={() => { setSample(true); setRun(sampleRun()); go("plan"); }}
          />
        )}
      </Shell>
    </>
  );
}
