import type { Run, RunOutcome } from "../engine/types";
import { isUnedited } from "./defaults";
import type { Household } from "./types";
import type { Unfinished } from "./unfinished";

/** Every GitHub Pages site of an account shares one storage area, so the keys name this app. */
const KEY = "life-model.household";
const RESULTS_KEY = "life-model.results";
const BEFORE_KEY = "life-model.before";
const ABOUT_KEY = "life-model.saved";

/** What a page says of the household that it saves, beside it: other versions of the page do not know of this. */
interface About {
  /** The text of that household. Another one was saved by a page that says nothing. */
  of: string | null;
  /** The same for as long as each household saved is an edit of the one saved before. */
  origin: string;
  unfinished?: Unfinished;
}

/** The text of the saved household as this page last read or wrote it, and its origin. Any other is from another tab. */
let known: string | null = null;
let origin = newOrigin();

/** A label that no other household's origin has: it only tells households apart. */
function newOrigin(): string {
  const parts = crypto.getRandomValues(new Uint32Array(2));
  return `${Date.now()}-${parts[0].toString(36)}${parts[1].toString(36)}`;
}

function readAnyAbout(): About | null {
  try {
    return JSON.parse(localStorage.getItem(ABOUT_KEY) ?? "null");
  } catch {
    return null;
  }
}

/** What is said of the stored household; null when that is nothing. */
function readAbout(): About | null {
  try {
    const about = readAnyAbout();
    return about && about.of === localStorage.getItem(KEY) ? about : null;
  } catch {
    return null;
  }
}

function writeAbout(about: About): void {
  try {
    const text = JSON.stringify(about);
    if (localStorage.getItem(ABOUT_KEY) !== text) localStorage.setItem(ABOUT_KEY, text);
  } catch {
    // Other tabs then take the household for another one, and say so.
  }
}

/** What is stored for a household: nothing for a new one that was never edited, since today's may be better. */
const textOf = (household: Household) => (isUnedited(household) ? null : JSON.stringify(household));

/**
 * The saved household, for the page to go on from: what another tab saved until now is then no longer in the way. Null when
 * nothing is saved, or only a new household that was never edited: today's may be better.
 */
export function loadSaved(): Household | null {
  try {
    known = localStorage.getItem(KEY);
    origin = readAbout()?.origin ?? newOrigin();
    const saved = JSON.parse(known ?? "null");
    return saved?.meta && Array.isArray(saved.people) && !isUnedited(saved) ? saved : null;
  } catch {
    return null;
  }
}

/** Whether `household` is what the browser holds: "refused" when it keeps nothing, as some do in private windows, and
 * "elsewhere" when it holds what another tab saved since this page last read or wrote it. */
export type Saved = "saved" | "refused" | "elsewhere";

/** The number that was half typed when the saved household was, if one was. */
export const loadUnfinished = (): Unfinished | null => readAbout()?.unfinished ?? null;

/** Say that what is saved from now on is no edit of the household saved before, but another one. */
export function startAnew(): void {
  origin = newOrigin();
}

/**
 * Save a household, but not over another tab's unless told to, with the number in it that is half typed.
 *
 * What is stored already is not written again. A page hears of what another one saves a moment later, so what it shows of that may
 * have been changed once more by then: writing it back would undo the change.
 */
export function save(household: Household, overwrite = false, unfinished?: Unfinished): Saved {
  try {
    if (!overwrite && isChangedElsewhere(household)) return "elsewhere";
    const text = textOf(household);
    const isStored = text === localStorage.getItem(KEY);
    if (overwrite) startAnew();
    else if (text !== known && isStored) origin = readAbout()?.origin ?? origin;
    // What is said of any other household may be of one that another tab is about to save.
    const isOfNext = isStored && text === known && (readAnyAbout() ?? { of: text }).of !== text;
    if (overwrite || !isOfNext) writeAbout({ of: text, origin, unfinished }); // first, since the household is what other tabs hear of
    if (!isStored && text === null) localStorage.removeItem(KEY);
    else if (!isStored && text !== null) localStorage.setItem(KEY, text);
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

/** Whether the browser has this household, as far as this page knows. */
export const isSaved = (household: Household): boolean => textOf(household) === known;

/**
 * What the stored household is to the one that this page last read or wrote: "edited" when it is that one with further edits,
 * "another" when it is a different one or takes its place, and "gone" when nothing is stored, as after the visitor has cleared the
 * browser's data.
 */
export function whatIsStored(): "edited" | "another" | "gone" {
  const about = readAbout();
  if (about) return about.origin === origin ? "edited" : "another";
  return savedText() === null ? "gone" : "another";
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
    localStorage.removeItem(ABOUT_KEY);
  } catch {
    // Nothing was saved.
  }
}
