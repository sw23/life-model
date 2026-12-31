import { beforeEach, expect, it, vi } from "vitest";
import { newHousehold } from "./edit";
import type { Household } from "./types";

const store = new Map<string, string>();
let refuses = false;
beforeEach(() => {
  store.clear();
  refuses = false;
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      if (refuses) throw new Error("no");
      store.set(key, value);
    },
    removeItem: (key: string) => store.delete(key),
  });
});

/** The storage of a page of its own. */
async function openTab() {
  vi.resetModules();
  return import("./storage");
}

const named = (name: string): Household => ({ ...newHousehold(2026), meta: { ...newHousehold(2026).meta, name } });

it("does not save over what another tab saved, unless told to", async () => {
  const one = await openTab();
  one.save(named("First"));
  const two = await openTab();
  expect(two.loadSaved()).toEqual(named("First"));
  expect(two.save(named("Second"))).toBe("saved");

  expect(one.isChangedElsewhere(named("First"))).toBe(true);
  expect(one.save(named("Third"))).toBe("elsewhere");
  expect(two.loadSaved()).toEqual(named("Second"));

  expect(one.save(named("Third"), true)).toBe("saved");
  expect(one.save(named("Fourth"))).toBe("saved");
  expect(two.isChangedElsewhere(named("Second"))).toBe(true);
  expect(two.loadSaved()).toEqual(named("Fourth"));
  expect(two.isChangedElsewhere(named("Fourth"))).toBe(false);
  expect(two.save(named("Fifth"))).toBe("saved");
});

it("goes on saving when another tab comes to the same household, or goes back to the last one", async () => {
  const one = await openTab();
  one.save(named("First"));
  const two = await openTab();
  two.loadSaved();
  two.save(named("Second"));
  expect(one.save(named("Second"))).toBe("saved");
  two.save(named("Third"));
  two.save(named("Second"));
  expect(one.isChangedElsewhere(named("Fourth"))).toBe(false);
});

it("notices a household that another tab saved first, and one that it started over", async () => {
  const [one, two] = [await openTab(), await openTab()];
  one.loadSaved();
  two.loadSaved();
  expect(one.save(newHousehold(2026))).toBe("saved");
  two.save(named("First"));
  expect(one.save(named("Second"))).toBe("elsewhere");
  one.loadSaved();
  two.save(newHousehold(2026));
  expect(one.isChangedElsewhere(named("First"))).toBe(true);
  expect(one.loadSaved()).toBeNull();
});

it("says when the browser keeps nothing", async () => {
  refuses = true;
  expect((await openTab()).save(named("First"))).toBe("refused");
});
