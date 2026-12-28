import { describe, expect, it } from "vitest";
import {
  addEvent,
  addItem,
  addPerson,
  areMarried,
  EVENT_ACTIONS,
  type EventAction,
  freeId,
  housingChoices,
  newHome,
  newHousehold,
  newJob,
  newRental,
  removeEvent,
  removeItem,
  removePerson,
  setAge,
  setMarried,
} from "./edit";
import type { Household } from "./types";

const couple: Household = {
  spec_version: 2,
  meta: { name: "Test", start_year: 2026 },
  people: [
    {
      id: "john",
      name: "John",
      age: 44,
      birth: "1981-06",
      retirement_age: 60,
      jobs: [{ id: "john_job", company: "A", salary_annual: 1 }],
      accounts: [
        { kind: "401k", job: "john_job", pretax_balance: 5, pretax_contrib_pct: 10, match_tiers: [{}] },
        { kind: "bank", id: "john_bank", balance: 7 },
      ],
    },
    { id: "jane", name: "Jane", age: 45, retirement_age: 60 },
  ],
  relationships: { marriages: [{ spouses: ["john", "jane"] }] },
  events: [
    { id: "raise", person: "john", action: "change_job", job: "john_job", at: { year: 2030 } },
    { id: "later", person: "jane", action: "claim_social_security", at: { relative: { after: "raise", years: 1 } } },
    { id: "trip", person: "jane", name: "john", action: "one_time_expense", at: { year: 2030 } },
    { id: "save", person: "jane", action: "contribute", account: "john_bank", at: { year: 2030 } },
  ],
};
const eventIds = (household: Household) => (household.events ?? []).map(({ id }) => id);

describe("household edits", () => {
  it("moves the birth year with the age", () => {
    expect(setAge(couple, 0, 50).people[0]).toMatchObject({ age: 50, birth: "1975-06" });
    expect(setAge(couple, 1, 50).people[1]).not.toHaveProperty("birth");
  });

  it("removes a person with their marriage and every event that depends on them", () => {
    const next = removePerson(couple, 0);
    expect(next.people.map(({ id }) => id)).toEqual(["jane"]);
    expect(next).not.toHaveProperty("relationships");
    expect(eventIds(next)).toEqual(["trip"]); // a name is not a reference
  });

  it("keeps a removed job's 401(k) balance and stops its contributions", () => {
    const next = removeItem(couple, 0, "jobs", 0);
    expect(next.people[0].jobs).toEqual([]);
    expect(next.people[0].accounts?.[0]).toEqual({ kind: "401k", pretax_balance: 5 });
    expect(eventIds(next)).toEqual(["trip", "save"]);
  });

  it("removes the events that name a removed account", () => {
    expect(eventIds(removeItem(couple, 0, "accounts", 1))).toEqual(["raise", "later", "trip"]);
  });

  it("gives new people and jobs unused ids", () => {
    let household = addPerson(addPerson(newHousehold(2026)));
    household = addPerson(removePerson(household, 1));
    household = addItem(household, 0, "jobs", newJob(freeId(household, "person_1_job")));
    const ids = household.people.flatMap((person) => [person.id, ...(person.jobs ?? []).map(({ id }) => id)]);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("marries and unmarries two people", () => {
    const household = addPerson(newHousehold(2026));
    const [a, b] = household.people.map(({ id }) => id);
    const married = setMarried(household, a, b, true);
    expect(areMarried(married, a, b)).toBe(true);
    expect(setMarried(married, b, a, false)).toEqual(household);
  });

  it("keeps a removed child's 529 plan without its beneficiary", () => {
    let household = addItem(newHousehold(2026), 0, "children", { id: "kid", name: "Kid", birth_year: 2020 });
    household = addItem(household, 0, "accounts", { kind: "529", beneficiary: "kid", balance: 9 });
    const next = removeItem(household, 0, "children", 0);
    expect(next.people[0].children).toEqual([]);
    expect(next.people[0].accounts?.at(-1)).toEqual({ kind: "529", balance: 9 });
  });

  it("adds every kind of event, with ids for what they name", () => {
    let household = addItem(newHousehold(2026), 0, "housing", { ...newHome("x"), id: undefined });
    household = addItem(household, 0, "housing", newRental("flat"));
    for (const action of Object.keys(EVENT_ACTIONS) as EventAction[]) {
      const next = addEvent(household, action, "CA");
      if (typeof next === "string") throw new Error(next);
      household = next;
    }
    expect(household.events).toHaveLength(Object.keys(EVENT_ACTIONS).length);
    const sale = household.events?.find(({ action }) => action === "sell_home");
    expect(sale?.home).toBe(household.people[0].housing?.[0].id);
    expect(sale?.home).toBeTypeOf("string");
  });

  it("explains why an event cannot be added", () => {
    expect(addEvent(newHousehold(2026), "sell_home", "CA")).toBe("Add a home first.");
  });

  it("removes the sale of a home with the event that buys it", () => {
    const bought = addEvent(newHousehold(2026), "buy_home", "CA") as Household;
    expect(housingChoices(bought, "home")).toHaveLength(1);
    const sold = addEvent(bought, "sell_home", "CA") as Household;
    expect(removeEvent(sold, 0)).toEqual(newHousehold(2026));
  });

  it("does not change its argument", () => {
    const before = structuredClone(couple);
    removePerson(couple, 0);
    removeItem(couple, 0, "jobs", 0);
    addItem(couple, 1, "accounts", { kind: "bank" });
    expect(couple).toEqual(before);
  });
});
