import { expect, it } from "vitest";
import { followAccepted } from "./accepted";
import { removeEvent, removeItem, removeMortgage, removePerson, setMarried, updateEvent, updateItem } from "./edit";
import type { Account, Household, Person } from "./types";

const roth = (growth_pct: number, more: Partial<Account> = {}): Account => ({ kind: "roth_ira", balance: 100, growth_pct, ...more });
const person = (id: string, accounts: Account[]): Person => ({ id, name: id, age: 45, retirement_age: 65, accounts });
const BANK: Account = { kind: "bank", balance: 5, interest_pct: 0.04 };

/** Pat and Sam, with a warning accepted at `path`. */
const accepting = (path: string, pat: Account[], sam: Account[], married = true): Household => ({
  spec_version: 2,
  meta: { name: "x", start_year: 2026, accepted_warnings: [`fraction_percent@${path}`] },
  people: [person("pat", pat), person("sam", sam)],
  ...(married && { relationships: { marriages: [{ spouses: ["pat", "sam"] }] } }),
});
/** Where the warning is accepted after an edit; undefined when it is no more. */
const place = (before: Household, edit: (household: Household) => Household) =>
  (followAccepted(before, edit(before)).meta.accepted_warnings as string[] | undefined)?.[0].split("@")[1];

it("follows a position after an id", () => {
  const start = accepting("people[sam].accounts[2].growth_pct", [BANK], [BANK, { kind: "brokerage" }, roth(0.05), roth(0.06)]);
  expect(place(start, (household) => removeItem(household, 1, "accounts", 1))).toBe("people[sam].accounts[1].growth_pct");
  expect(place(start, (household) => removeItem(household, 1, "accounts", 2))).toBeUndefined();
  expect(place(start, (household) => removePerson(household, 0))).toBe("people[sam].accounts[2].growth_pct");
  expect(place(start, (household) => removePerson(household, 1))).toBeUndefined();
});

it("keeps the id of what stays, and nothing for one that is gone", () => {
  const ids = [{ ...BANK, id: "a-bank" }, roth(0.05, { id: "my roth" }), roth(0.06, { id: "r2" })];
  const start = accepting("people[sam].accounts[my roth].growth_pct", [BANK], ids);
  expect(place(start, (household) => removeItem(household, 1, "accounts", 0))).toBe("people[sam].accounts[my roth].growth_pct");
  expect(place(start, (household) => removeItem(household, 1, "accounts", 1))).toBeUndefined();
  expect(place(accepting("people[nobody].accounts[7].x", [BANK], ids), (household) => removeItem(household, 1, "accounts", 1))).toBe("people[nobody].accounts[7].x");
});

it("goes with a joint account to the spouse, by position or by id", () => {
  const fund: Account = { kind: "brokerage", balance: 2, joint: true, community_property: true, growth_pct: 0.05 };
  const after = (path: string, more: Partial<Account> = {}) => place(accepting(path, [BANK, { ...fund, ...more }], [BANK]), (household) => removePerson(household, 0));
  expect(after("people[0].accounts[1].growth_pct")).toBe("people[0].accounts[0].growth_pct");
  expect(after("people[pat].accounts[jf].growth_pct", { id: "jf" })).toBe("people[sam].accounts[jf].growth_pct");
});

it("stays with a bank account that a joint one is put before", () => {
  const start = accepting("people[1].accounts[0].interest_pct", [{ kind: "bank", balance: 1, joint: true }], [BANK]);
  expect(place(start, (household) => removePerson(household, 0))).toBe("people[0].accounts[1].interest_pct");
});

it("tells accounts that are alike apart by their order", () => {
  const start = accepting("people[0].accounts[2].growth_pct", [BANK, { ...roth(0.05), joint: true }, { ...roth(0.05), joint: true }], [BANK]);
  expect(place(start, (household) => setMarried(household, "pat", "sam", false))).toBe("people[0].accounts[2].growth_pct");
  expect(place(start, (household) => removePerson(household, 0))).toBe("people[0].accounts[1].growth_pct");
  expect(place(start, (household) => removeItem(household, 0, "accounts", 1))).toBe("people[0].accounts[1].growth_pct");
});

it("stays with an item that is edited", () => {
  const start = accepting("people[0].accounts[1].growth_pct", [BANK, roth(0.05), roth(0.05)], [BANK]);
  expect(place(start, (household) => updateItem(household, 0, "accounts", 1, { balance: 7 }))).toBe("people[0].accounts[1].growth_pct");
});

it("goes with a mortgage, by position or by id", () => {
  const home = { kind: "home", id: "house", mortgage: { rate_pct: 0.5 } };
  const events = [{ id: "e", person: "pat", action: "buy_home", at: { year: 2030 }, home }];
  for (const [path, edit] of [
    ["people[0].housing[0].mortgage.rate_pct", (household: Household) => removeMortgage(household, 0, 0)],
    ["people[pat].housing[house].mortgage.rate_pct", (household: Household) => removeMortgage(household, 0, 0)],
    ["events[0].home.mortgage.rate_pct", (household: Household) => updateEvent(household, 0, { home: { kind: "home", id: "house" } })],
  ] as const) {
    const start = accepting(path, [BANK], [BANK]);
    const owning = { ...start, people: [{ ...start.people[0], housing: [home] }, start.people[1]], events };
    expect(place(owning, edit), path).toBeUndefined();
    expect(place(owning, (household) => removeItem(household, 1, "accounts", 0)), path).toBe(path);
  }
  // A field without a value still has a place, and a place that never was one stays for the simulator to tell of.
  const start = accepting("people[0].accounts[1].growth_pct", [BANK, roth(0.05)], [BANK]);
  expect(place(start, (household) => updateItem(household, 0, "accounts", 1, { growth_pct: undefined }))).toBe("people[0].accounts[1].growth_pct");
  const none = accepting("people[0].housing[0].mortgage.rate_pct", [BANK], [BANK]);
  expect(place(none, (household) => updateItem(household, 0, "accounts", 0, { balance: 7 }))).toBe("people[0].housing[0].mortgage.rate_pct");
});

it("follows an event", () => {
  const events = [2030, 2031].map((year, i) => ({ id: `e${i}`, person: "sam", action: "change_spending", at: { year }, change_pct: 0.5 }));
  const start = { ...accepting("events[1].change_pct", [BANK], [BANK]), events };
  expect(place(start, (household) => removeEvent(household, 0))).toBe("events[0].change_pct");
});
