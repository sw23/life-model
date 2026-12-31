import { describe, expect, it } from "vitest";
import { followAccepted } from "./accepted";
import { questionToRemove, removePerson } from "./edit";
import type { Household, Housing, Person } from "./types";

const HOME: Housing = { kind: "home", id: "home", name: "Family home", purchase_price: 500000, mortgage: { balance: 200000, rate_pct: 5 } };
const LINE = { kind: "heloc", id: "line", home: "home", balance: 9000 };
const STUDENT = { kind: "student", id: "study", balance: 7000 };
const person = (id: string, name: string, more: Partial<Person> = {}): Person => {
  return { id, name, age: 45, retirement_age: 65, accounts: [{ kind: "bank", id: `${id}_bank`, balance: 1 }], ...more };
};
const couple = (pat: Partial<Person>, sam: Partial<Person> = {}, more: Partial<Household> = {}): Household => ({
  spec_version: 2,
  meta: { name: "Couple", start_year: 2026 },
  people: [person("pat", "Pat", pat), person("sam", "Sam", sam)],
  relationships: { marriages: [{ spouses: ["pat", "sam"] }] },
  ...more,
});
function removed(household: Household, index = 0) {
  const notes: string[] = [];
  const next = removePerson(household, index, notes);
  return { next, left: next.people[0], notes };
}

describe("removing the spouse who lists the family home", () => {
  const events = [
    { id: "sale", person: "sam", action: "sell_home", at: { year: 2035 }, home: "home" },
    { id: "draw", person: "sam", action: "heloc_draw", at: { year: 2030 }, heloc: "line", amount: 9 },
  ];
  const cabin = { kind: "home", id: "cabin", name: "Cabin" };
  const start = couple({ housing: [HOME], debts: [STUDENT, LINE], children: [{ name: "Casey", birth_year: 2015 }] }, { housing: [cabin], debts: [{ kind: "car" }] }, { events });

  it("leaves the home to the other, with its mortgage, the loans on it and what is planned for it", () => {
    const { next, left, notes } = removed(start);
    expect(left).toMatchObject({ name: "Sam", housing: [HOME, cabin], debts: [{ kind: "car" }, LINE] });
    expect(next.events).toEqual(events);
    expect(notes).toEqual([
      "Pat's Bank account, Student loan and child Casey went too.",
      "The Family home is only Sam's now, with its mortgage and home equity line.",
    ]);
  });

  it("keeps the order of the homes when the other is listed first", () => {
    const { left } = removed({ ...start, people: [start.people[1], start.people[0]] }, 1);
    expect(left.housing).toEqual([cabin, HOME]);
  });

  it("says before what goes and what stays", () => {
    expect(questionToRemove(start, 0)).toBe("Remove Pat, with their accounts, debts and children? Sam keeps the Family home, which is joint.");
    const joint = { kind: "brokerage", id: "fund", joint: true };
    const more = couple({ jobs: [{ salary_annual: 1 }], accounts: [joint], housing: [HOME, { ...cabin, joint: false }] }, {}, { events: [{ ...events[0], person: "pat" }] });
    expect(questionToRemove(more, 0)).toBe(
      "Remove Pat, with their jobs, housing and events? Sam keeps the Brokerage account and Family home, which are joint.",
    );
    expect(questionToRemove(couple({ accounts: [], name: "" }), 0)).toBe("Remove Unnamed?");
  });
});

it("takes a home that was only theirs, and one of someone without a spouse", () => {
  const alone = { ...HOME, joint: false };
  const line = { ...LINE, id: "other_line" };
  const { left, notes } = removed(couple({ accounts: [], housing: [alone], debts: [LINE] }, { debts: [line] }));
  expect(left).not.toHaveProperty("housing");
  expect(left).not.toHaveProperty("debts");
  expect(notes).toEqual(["Pat's Family home and Home equity line went too.", "Sam's home equity line on the home went with it."]);
  const { left: friend } = removed(couple({ housing: [HOME] }, {}, { relationships: undefined }));
  expect(friend).not.toHaveProperty("housing");
});

it("keeps a warning accepted for the home with it", () => {
  const start = couple({ housing: [HOME] }, { housing: [{ kind: "rental" }] });
  const accepting = { ...start, meta: { ...start.meta, accepted_warnings: ["fraction_percent@people[0].housing[0].mortgage.rate_pct"] } };
  expect(followAccepted(accepting, removePerson(accepting, 0)).meta.accepted_warnings).toEqual(accepting.meta.accepted_warnings);
});
