import { useEffect, useState } from "react";
import { api, type Features } from "./api";
import { SampleBanner } from "./components/SampleBanner";
import { type Run, sampleRun } from "./run";
import { Home } from "./screens/Home";
import { Money } from "./screens/Money";
import { Plan } from "./screens/Plan";
import homeSample from "./samples/home.json";
import { useWaking } from "./waking";

type Screen = "home" | "plan" | "money";

function screenFromHash(): Screen {
  const name = window.location.hash.split("/")[1];
  return name === "plan" || name === "money" ? name : "home";
}

// The money run's id is in the address (#/money/<id>), so a reload comes back to it.
const runFromHash = () => /^#\/money\/([0-9a-f-]{36})$/.exec(window.location.hash)?.[1] ?? null;

export function App() {
  const waking = useWaking();
  const [screen, setScreen] = useState<Screen>(screenFromHash);
  const [runId, setRunId] = useState<string | null>(runFromHash);
  const [goal, setGoal] = useState("");
  const [features, setFeatures] = useState<Features | null>(null);
  const [featuresError, setFeaturesError] = useState<string | null>(null);
  const [sample, setSample] = useState(false);
  const [run, setRun] = useState<Run>({ used: [] });
  const [language, setLanguage] = useState(() => localStorage.getItem("resolute-language") ?? "en-IN");

  useEffect(() => {
    api.features().then(setFeatures, (e: Error) => setFeaturesError(e.message));
  }, []);
  useEffect(() => {
    const onHash = () => { setScreen(screenFromHash()); setRunId(runFromHash()); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => localStorage.setItem("resolute-language", language), [language]);
  // Nothing is kept between visits, so a reload on #/plan starts again at Home.
  const hasRun = Boolean(run.mind || run.sheet);
  useEffect(() => {
    if (screen === "plan" && !hasRun) history.replaceState(null, "", "#/");
  }, [screen, hasRun]);

  // Sample mode belongs to the Plan screen. Anywhere else, the next run is the user's own.
  useEffect(() => {
    if (screen !== "plan" && sample) { setSample(false); setRun({ used: [] }); }
  }, [screen, sample]);

  const go = (to: Screen) => {
    window.location.hash = to === "home" ? "#/" : `#/${to}`;
    setScreen(to);
    window.scrollTo(0, 0);
  };
  const openMoney = (text: string) => { setGoal(text); setRunId(null); go("money"); };
  const showRun = (id: string) => {
    window.location.hash = `#/money/${id}`;
    setRunId(id);
    window.scrollTo(0, 0);
  };
  // Sample mode still uses the live flags when they loaded; otherwise those recorded with the sample.
  const shown: Features | null = sample && !features
    ? { ...homeSample.features, notes_privacy: "" }
    : features;

  return (
    <>
      <a
        href="#main"
        onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-10 focus:bg-card focus:px-3 focus:py-2">
        Skip to the main content
      </a>
      <div role="status">
        {waking && (
          <p className="border-b border-highlight bg-page px-4 py-2 text-sm sm:px-8">
            <span aria-hidden="true">⏳ </span>Starting up, this can take a minute.
          </p>
        )}
      </div>
      {sample && <SampleBanner onLeave={() => { setSample(false); setRun({ used: [] }); go("home"); }} />}
      {screen === "plan" && hasRun ? (
        <Plan run={run} features={shown} sample={sample} onBack={() => go("home")}
          onMoney={openMoney}
          onUse={(product) => setRun((r) => (r.used.includes(product) ? r : { ...r, used: [...r.used, product] }))} />
      ) : screen === "money" ? (
        <Money goal={goal} runId={runId} onRun={showRun} onAgain={openMoney} onBack={() => go("home")} />
      ) : (
        <Home
          onMoney={() => openMoney("")}
          features={shown}
          featuresError={sample ? null : featuresError}
          language={language}
          onLanguage={setLanguage}
          onRun={(next) => { setRun(next); go("plan"); }}
          onTrySample={() => { setSample(true); setRun(sampleRun()); go("plan"); }}
        />
      )}
    </>
  );
}
