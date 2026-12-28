import { describe, expect, it } from "vitest";
import {
  addAccount,
  addJob,
  addPerson,
  areMarried,
  newHousehold,
  removeAccount,
  removeJob,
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
    { id: "raise", person: "john", action: "change_job", job: "john_job" },
    { id: "later", person: "jane", action: "retire", at: { relative: { after: "raise", years: 1 } } },
    { id: "trip", person: "jane", name: "john", action: "one_time_expense" },
    { id: "save", person: "jane", action: "contribute", account: "john_bank" },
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
    const next = removeJob(couple, 0, 0);
    expect(next.people[0].jobs).toEqual([]);
    expect(next.people[0].accounts?.[0]).toEqual({ kind: "401k", pretax_balance: 5 });
    expect(eventIds(next)).toEqual(["trip", "save"]);
  });

  it("removes the events that name a removed account", () => {
    expect(eventIds(removeAccount(couple, 0, 1))).toEqual(["raise", "later", "trip"]);
  });

  it("gives new people and jobs unused ids", () => {
    let household = addPerson(addPerson(newHousehold(2026)));
    household = addPerson(removePerson(household, 1));
    household = addJob(household, 0);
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

  it("does not change its argument", () => {
    const before = structuredClone(couple);
    removePerson(couple, 0);
    removeJob(couple, 0, 0);
    addAccount(couple, 1, "bank");
    expect(couple).toEqual(before);
  });
});
