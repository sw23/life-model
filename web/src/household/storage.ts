import type { Run, RunOutcome } from "../engine/types";
import { isUnedited } from "./defaults";
import type { Household } from "./types";

/** Every GitHub Pages site of an account shares one storage area, so the keys name this app. */
const KEY = "life-model.household";
const RESULTS_KEY = "life-model.results";
const BEFORE_KEY = "life-model.before";

/** The text of the saved household as this page last read or wrote it. Any other is from another tab. */
let known: string | null = null;

/** What is stored for a household: nothing for a new one that was never edited, since today's may be better. */
const textOf = (household: Household) => (isUnedited(household) ? null : JSON.stringify(household));

/**
 * The saved household, for the page to go on from: what another tab saved until now is then no longer in the way. Null when
 * nothing is saved, or only a new household that was never edited: today's may be better.
 */
export function loadSaved(): Household | null {
  try {
    known = localStorage.getItem(KEY);
    const saved = JSON.parse(known ?? "null");
    return saved?.meta && Array.isArray(saved.people) && !isUnedited(saved) ? saved : null;
  } catch {
    return null;
  }
}

/** Whether `household` is what the browser holds: "refused" when it keeps nothing, as some do in private windows, and
 * "elsewhere" when it holds what another tab saved since this page last read or wrote it. */
export type Saved = "saved" | "refused" | "elsewhere";

/** Save a household, but not over another tab's unless told to. */
export function save(household: Household, overwrite = false): Saved {
  try {
    if (!overwrite && isChangedElsewhere(household)) return "elsewhere";
    const text = textOf(household);
    if (text === null) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, text);
    known = text;
    return "saved";
  } catch {
    return "refused";
  }
}

/** Whether another tab has saved a household other than this one. */
export function isChangedElsewhere(household: Household): boolean {
  try {
    const stored = localStorage.getItem(KEY);
    return stored !== known && stored !== textOf(household);
  } catch {
    return false;
  }
}

/** Call `check` when another tab may have saved a household; the function returned stops that. */
export function watchSaved(check: () => void): () => void {
  const onStorage = ({ key }: StorageEvent) => {
    if (key === KEY || key === null) check();
  };
  // A page that the browser had put to sleep may have missed the event.
  const onVisible = () => {
    if (document.visibilityState === "visible") check();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener("pageshow", onVisible);
  document.addEventListener("visibilitychange", onVisible);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener("pageshow", onVisible);
    document.removeEventListener("visibilitychange", onVisible);
  };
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

/** The household that a comparison starts from. Its outcome is null until this build has simulated it. */
export interface Before {
  household: Household;
  outcome: RunOutcome | null;
}

/** Keep what the household is compared with, or forget it. */
export function saveBefore(before: Before | null): void {
  try {
    if (before === null) localStorage.removeItem(BEFORE_KEY);
    else localStorage.setItem(BEFORE_KEY, JSON.stringify({ build: __BUILD__, ...before }));
  } catch {
    // The comparison lasts until the page is closed.
  }
}

export function loadBefore(): Before | null {
  try {
    const saved = JSON.parse(localStorage.getItem(BEFORE_KEY) ?? "null");
    if (!saved?.household?.meta || !Array.isArray(saved.household.people)) return null;
    return { household: saved.household, outcome: saved.build === __BUILD__ ? saved.outcome : null };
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
    localStorage.removeItem(BEFORE_KEY);
  } catch {
    // Nothing was saved.
  }
}
