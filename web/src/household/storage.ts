import type { Household } from "./types";

/** Every GitHub Pages site of an account shares one storage area, so the key names this app. */
const KEY = "life-model.household";

export function loadSaved(): Household | null {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return saved?.meta && Array.isArray(saved.people) ? saved : null;
  } catch {
    return null;
  }
}

/** False when the browser refuses, as some do in private windows. */
export function save(household: Household): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(household));
    return true;
  } catch {
    return false;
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
  } catch {
    // Nothing was saved.
  }
}
