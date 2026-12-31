import { beforeEach, expect, it, vi } from "vitest";
import { newHousehold, setAge } from "./edit";
import type { Household } from "./types";

const HOUSEHOLD = "life-model.household";
const store = new Map<string, string>();
let room = Infinity;
beforeEach(() => {
  store.clear();
  room = Infinity;
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      if (value.length > room) throw new Error("full");
      store.set(key, value);
    },
    removeItem: (key: string) => store.delete(key),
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

it("tells the same household with edits from another one", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const two = await openTab();
  two.save(named("Ours, edited"));
  two.save(named("Ours, edited twice"));
  expect(one.whatIsStored()).toBe("edited");
  one.loadSaved();
  one.save(named("Edited here"));
  expect(two.whatIsStored()).toBe("edited");
  two.loadSaved();
  two.startAnew();
  two.save(named("An example"));
  expect(one.whatIsStored()).toBe("another");
  two.save(named("An example, edited"));
  expect(one.whatIsStored()).toBe("another");
  one.loadSaved();
  two.save(named("An example, edited again"));
  expect(one.whatIsStored()).toBe("edited");
});

it("takes one kept in place of another tab's for another one", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const two = await openTab();
  two.save(named("Theirs"));
  expect(one.save(named("Mine"))).toBe("elsewhere");
  expect(one.save(named("Mine"), true)).toBe("saved");
  expect(two.whatIsStored()).toBe("another");
});

it("goes on from another tab that has come to the same household", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const two = await openTab();
  two.startAnew();
  two.save(named("Both"));
  expect(one.save(named("Both"))).toBe("saved");
  one.save(named("Both, edited"));
  expect(two.whatIsStored()).toBe("edited");
});

it("takes what a page of another version saved for another one, and that page can read what this one saves", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  expect(JSON.parse(store.get(HOUSEHOLD) ?? "")).toEqual(named("Ours"));
  store.set(HOUSEHOLD, JSON.stringify(named("Theirs")));
  expect(one.whatIsStored()).toBe("another");
  expect(one.loadUnfinished()).toBeNull();
});

it("knows a household that was started over from one that was cleared away", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  const two = await openTab();
  two.startAnew();
  two.save(newHousehold(2026)); // which is not stored
  expect(store.has(HOUSEHOLD)).toBe(false);
  expect(one.whatIsStored()).toBe("another");
  store.clear();
  expect(one.whatIsStored()).toBe("gone");
  one.save(named("Ours"));
  store.delete(HOUSEHOLD); // as an earlier version starts over
  expect(one.whatIsStored()).toBe("gone");
});

it("keeps a number that is half typed with the household it is in", async () => {
  const before = named("Ours");
  const half = setAge(before, 0, 4);
  const one = await openTab();
  one.save(half, false, { before, half });
  const two = await openTab(); // which saves it as it is
  two.save(half, false, { before, half });
  expect(two.loadUnfinished()).toEqual({ before, half });
  two.save(before);
  expect(two.loadUnfinished()).toBeNull();
});

it("saves a household for which there is room, though not for what is said of it", async () => {
  const one = await openTab();
  one.save(named("Ours"));
  room = JSON.stringify(named("Second")).length + 10;
  expect(one.save(named("Second"))).toBe("saved");
  expect(one.isSaved(named("Second"))).toBe(true);
  room = 0;
  expect(one.save(named("Third"))).toBe("refused");
  expect(one.isSaved(named("Third"))).toBe(false);
});
