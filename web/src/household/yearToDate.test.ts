import { describe, expect, it } from "vitest";
import { removeItem, removePerson, setYears } from "./edit";
import type { Household } from "./types";

const withheld = (employer: string) => ({ employer, federal: 3000 });
/** What the simulator saves of a couple in July: one earns at a job, and both had accounts of somebody who died in May. */
const saved = (): Household => ({
  spec_version: 2,
  meta: { name: "Test", start_year: 2026, start: "2026-07" },
  people: [
    {
      id: "john",
      name: "John",
      age: 50,
      retirement_age: 65,
      jobs: [{ id: "job", company: "Example Analytics", salary_annual: 90000, year_to_date: { gross_pay: 45000 } }],
      accounts: [
        { kind: "bank", id: "cash", balance: 9000 },
        { kind: "brokerage", id: "one", balance: 1 },
        { kind: "brokerage", id: "two", balance: 1 },
        { kind: "brokerage", id: "three", balance: 1 },
      ],
      account_order: ["two", "one", "three"],
      year_to_date: {
        income: [
          { type: "interest", amount: 90, item: "cash" },
          { type: "wages", month: 3, amount: 9000, item: "job" },
          { type: "wages", amount: 5000 },
        ],
        us: { withheld: [withheld("Example Analytics"), withheld("Bargain Ben")] },
      },
    },
    { id: "jane", name: "Jane", age: 50, retirement_age: 65, year_to_date: {} },
  ],
  relationships: {
    final_returns: [
      {
        died: "2026-05",
        settled_by: "john",
        spouse: "jane",
        person: { id: "pat", name: "Pat", age: 80, year_to_date: { income: [{ type: "interest", amount: 5, item: "cash" }] } },
      },
    ],
  },
});
const finals = ({ relationships }: Household) => relationships?.final_returns as Record<string, unknown>[] | undefined;

describe("a household that starts in the middle of a year", () => {
  it("loses this year's income of an account that is removed, whoever had it", () => {
    const next = removeItem(saved(), 0, "accounts", 0);
    expect(next.people[0].year_to_date).toMatchObject({ income: [{ item: "job" }, { amount: 5000 }] });
    expect(finals(next)?.[0].person).toMatchObject({ year_to_date: {} });
    expect(JSON.stringify(next)).not.toContain('"cash"');
  });

  it("loses the pay of a job that is removed, and the taxes withheld from it", () => {
    const { year_to_date } = removeItem(saved(), 0, "jobs", 0).people[0];
    expect(year_to_date).toEqual({
      income: [{ type: "interest", amount: 90, item: "cash" }, { type: "wages", amount: 5000 }],
      us: { withheld: [withheld("Bargain Ben")] },
    });
  });

  it("keeps the order of the accounts that are left", () => {
    const next = removeItem(saved(), 0, "accounts", 2);
    expect(next.people[0].account_order).toEqual(["one", "three"]);
    expect(removeItem(next, 0, "accounts", 1).people[0].account_order).toBeUndefined();
  });

  it("does not name a person who is removed", () => {
    expect(finals(removePerson(saved(), 1))?.[0].spouse).toBeUndefined();
    expect(finals(removePerson(saved(), 0))).toBeUndefined();
  });

  it("moves to another year with those who died in it", () => {
    const next = setYears(saved(), { start_year: 2027 });
    expect([next.meta.start, finals(next)?.[0].died]).toEqual(["2027-07", "2027-05"]);
    expect(finals(next)?.[0].person).toMatchObject({ age: 81 });
  });

  it("is unchanged by an edit of something else", () => {
    expect(setYears(saved(), { end_year: 2040 }).relationships).toEqual(saved().relationships);
  });
});
