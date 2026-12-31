import { beforeEach, expect, it, vi } from "vitest";
import type { RunOutcome } from "../engine/types";
import { newHousehold } from "./edit";
import { discardSaved, loadBefore, loadResults, loadSaved, save, saveBefore, saveResults, savedText } from "./storage";
import type { Household } from "./types";

const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  });
  vi.stubGlobal("__BUILD__", "this build");
});

// As earlier versions of the site saved them.
const META = '"spec_version":2,"meta":{"name":"My household","start_year":2026,"end_year":2076}';
const LIFE = '"retirement_age":65,"spending":{"amount_annual":30000,"growth_pct":"economy"},"jobs":[{"id":"person_1_job_1","company":"Employer","salary_annual":70000,"raise_pct":"economy"}]';
const INVESTED =
  '"accounts":[{"kind":"bank","balance":10000},{"kind":"brokerage","id":"person_1_brokerage","balance":10000}],"savings_policy":{"cash_floor":10000,"sweep_to":"person_1_brokerage"}';
const HEALTH = '"healthcare":{"medical_costs":true,"medicare":true}';
const PENSION = '"public_pensions":[{"program":"social_security","claim_age":67,"assumed_career_start_age":22';
const EARLIER = [
  `{${META},"people":[{"id":"person_1","name":"Alex","age":35,${LIFE},"accounts":[{"kind":"bank","balance":10000}],${PENSION}}]}]}`,
  `{${META},"people":[{"id":"person_1","name":"Alex","age":35,"birth":"1991-01",${LIFE},${INVESTED},${PENSION}}]}]}`,
  `{${META},"people":[{"id":"person_1","name":"Alex","age":35,"birth":"1991-01",${LIFE},${INVESTED},${HEALTH},${PENSION}}]}]}`,
  `{${META},"people":[{"id":"person_1","name":"Alex","age":35,"birth":"1991-01",${LIFE},${INVESTED},${HEALTH},${PENSION},"fra_from_birth_year":true}]}]}`,
];

it.each(EARLIER)("replaces a new household of an earlier version that was never edited (%#)", (text) => {
  store.set("life-model.household", text);
  expect(loadSaved()).toBeNull();
});

it.each(EARLIER)("keeps one with any edit (%#)", (text) => {
  for (const [from, to] of [["70000", "70001"], ["Alex", "Sam"], ["2076", "2075"]]) {
    store.set("life-model.household", text.replace(from, to));
    expect(loadSaved()).toEqual(JSON.parse(text.replace(from, to)));
  }
});

it("saves a household only once it is edited", () => {
  const household = newHousehold(2026);
  expect(save(household)).toBe("saved");
  expect(savedText()).toBeNull();
  const edited: Household = { ...household, meta: { ...household.meta, name: "Ours" } };
  save(edited);
  expect(loadSaved()).toEqual(edited);
  save(household); // starting over
  expect(savedText()).toBeNull();
});

it("shows saved results only for the same household and build", () => {
  const household = newHousehold(2026);
  const outcome = { findings: [], nominal: null, real: null, deaths: [] } as RunOutcome;
  saveResults({ household, outcome });
  expect(loadResults(newHousehold(2026))).toEqual(outcome);
  expect(loadResults(newHousehold(2027))).toBeNull();
  vi.stubGlobal("__BUILD__", "the next build");
  expect(loadResults(household)).toBeNull();
  vi.stubGlobal("__BUILD__", "this build");
  discardSaved();
  expect(loadResults(household)).toBeNull();
});

it("keeps what a household is compared with, to simulate again in another build", () => {
  const household = newHousehold(2026);
  const outcome = { findings: [], nominal: null, real: null, deaths: [] } as RunOutcome;
  expect(loadBefore()).toBeNull();
  saveBefore({ household, outcome });
  expect(loadBefore()).toEqual({ household, outcome });
  vi.stubGlobal("__BUILD__", "the next build");
  expect(loadBefore()).toEqual({ household, outcome: null });
  saveBefore(null);
  expect(loadBefore()).toBeNull();
});
