import type { Run, RunOutcome } from "../engine/types";
import { isUnedited } from "./defaults";
import type { Household } from "./types";

/** Every GitHub Pages site of an account shares one storage area, so the keys name this app. */
const KEY = "life-model.household";
const RESULTS_KEY = "life-model.results";

/** Null when nothing is saved, or only a new household that was never edited: today's may be better. */
export function loadSaved(): Household | null {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return saved?.meta && Array.isArray(saved.people) && !isUnedited(saved) ? saved : null;
  } catch {
    return null;
  }
}

/** False when the browser refuses, as some do in private windows. */
export function save(household: Household): boolean {
  try {
    if (isUnedited(household)) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, JSON.stringify(household));
    return true;
  } catch {
    return false;
  }
}

/** Keep the results too, to show on the next visit while the simulator starts. */
export function saveResults({ household, outcome }: Run): void {
  try {
    localStorage.setItem(RESULTS_KEY, JSON.stringify({ build: __BUILD__, household: JSON.stringify(household), outcome }));
  } catch {
    // The next visit waits for the simulator.
  }
}

/** The saved results, if they are this household's and from this build: another's may differ in form or in figures. */
export function loadResults(household: Household): RunOutcome | null {
  try {
    const saved = JSON.parse(localStorage.getItem(RESULTS_KEY) ?? "null");
    return saved?.build === __BUILD__ && saved.household === JSON.stringify(household) ? saved.outcome : null;
  } catch {
    return null;
  }
}

/** The saved household as JSON text, which "Open file" reads. */
export function savedText(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function discardSaved(): void {
  try {
    localStorage.removeItem(KEY);
    localStorage.removeItem(RESULTS_KEY);
  } catch {
    // Nothing was saved.
  }
}
