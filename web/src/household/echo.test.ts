import { beforeEach, expect, it, vi } from "vitest";
import { newHousehold, setAge } from "./edit";
import type { Household } from "./types";

const HOUSEHOLD = "life-model.household";
const ABOUT = "life-model.saved";

/** What the browser holds, and every write to it. */
const store = new Map<string, string>();
let writes: string[] = [];
/** What a page still sees of it: a browser tells each page of another's writes a moment later, one after another. */
let seen: Map<string, string> | null = null;
beforeEach(() => {
  store.clear();
  writes = [];
  seen = null;
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => (seen ?? store).get(key) ?? null,
    setItem: (key: string, value: string) => {
      writes.push(key);
      seen?.set(key, value);
      store.set(key, value);
    },
    removeItem: (key: string) => {
      writes.push(key);
      seen?.delete(key);
      store.delete(key);
    },
  });
});

/** A page of its own that shows what is stored. */
async function openTab() {
  vi.resetModules();
  const tab = await import("./storage");
  const household = tab.loadSaved();
  if (household) tab.save(household);
  return tab;
}

const named = (name: string): Household => ({ ...newHousehold(2026), meta: { ...newHousehold(2026).meta, name } });

it("does not write back what another tab saved, which may have saved more since", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const two = await openTab();
  two.save(named("Ours, edited"));
  const then = new Map(store);
  two.save(named("Ours, edited twice"));

  seen = then; // the page has heard of the first edit only
  const followed = one.loadSaved();
  expect(followed).toEqual(named("Ours, edited"));
  expect(one.save(followed as Household)).toBe("saved");
  seen = null;
  expect(two.loadSaved()).toEqual(named("Ours, edited twice"));
  expect(one.isChangedElsewhere(named("Ours, edited"))).toBe(true);
  expect(one.whatIsStored()).toBe("edited");
});

it("writes nothing for a household that is stored as it is", async () => {
  const one = await openTab();
  const before = named("Ours");
  const half = setAge(before, 0, 4);
  one.save(half, false, { before, half });
  writes = [];
  const two = await openTab();
  expect(two.save(half, false, { before, half })).toBe("saved");
  expect(writes).toEqual([ABOUT, ABOUT]); // `openTab` saves it as complete, and then it is half typed again
  writes = [];
  two.save(half, false, { before, half });
  one.save(half, false, { before, half });
  expect(writes).toEqual([]);
  one.save(newHousehold(2026)); // which is not stored
  writes = [];
  one.save(newHousehold(2026));
  expect(writes).toEqual([]);
});

it("says of a household that an earlier version of the page saved where it is from, and leaves it as it is", async () => {
  store.set(HOUSEHOLD, JSON.stringify(named("Ours")));
  const one = await openTab();
  expect(writes).toEqual([ABOUT]);
  one.save(named("Ours, edited"));
  expect(writes).toEqual([ABOUT, ABOUT, HOUSEHOLD]);
});

it("leaves what another tab says of the household that it is about to save", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const then = new Map(store);
  const two = await openTab();
  two.startAnew();
  two.save(newHousehold(2026)); // which is not stored

  seen = new Map([...then, [ABOUT, store.get(ABOUT) ?? ""]]); // two is heard of in two parts, and this is the first
  const three = await openTab();
  expect(three.loadSaved()).toEqual(named("Ours"));
  seen = null;
  expect(three.isChangedElsewhere(named("Ours"))).toBe(true);
  expect(three.whatIsStored()).toBe("another"); // not "gone", as when the visitor clears the browser's data
});
