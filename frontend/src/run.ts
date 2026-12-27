// What one visit has produced so far, shared by the screens.
import type { MindResult, SortResult, TaskSheet } from "./api";
import home from "./samples/home.json";
import tasksheet from "./samples/tasksheet.json";

export interface Run {
  mind?: MindResult;
  sort?: SortResult;
  context?: string | null;
  sheet?: TaskSheet;
  used: string[]; // the Sarvam products this run used, for "Built with Sarvam"
}

// Recorded from the real API on 26 Dec 2026. Shown only with the "Sample data" banner.
export function sampleRun(): Run {
  const mind = home.mind_voice as MindResult;
  return {
    mind,
    sort: home.sort as SortResult,
    context: mind.heard,
    sheet: tasksheet.tasksheet as TaskSheet,
    used: ["Dictate", "Prism", "Document AI"],
  };
}
