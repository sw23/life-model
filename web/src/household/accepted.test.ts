import { expect, it } from "vitest";
import { followAccepted } from "./accepted";
import { setCountry } from "./country";
import { addAccount, addItem, addPerson, newDebt, newHousehold, removeItem, removePerson, setAge, updateItem, updatePerson } from "./edit";
import type { Household } from "./types";

const accepting = (household: Household, ...accepted_warnings: string[]): Household => ({ ...household, meta: { ...household.meta, accepted_warnings } });
const accepted = (before: Household, after: Household) => followAccepted(before, after).meta.accepted_warnings;

const start = accepting(
  updatePerson(addPerson(newHousehold(2026)), 1, { accounts: [{ kind: "bank", balance: 1 }, { kind: "brokerage", balance: 2 }, { kind: "roth_ira", balance: 3 }] }),
  "cash_not_invested",
  "fraction_percent@people[1].accounts[2].growth_pct",
  "zero_growth@people[person_2].jobs[0].raise_pct",
);
const [everywhere, inRoth, byId] = start.meta.accepted_warnings as string[];

it("keeps each warning that is accepted, whatever an edit changes", () => {
  for (const edited of [
    setAge(start, 1, 50),
    addAccount(start, 1, "hsa"),
    updateItem(start, 1, "accounts", 2, { balance: 9 }),
    addItem(start, 0, "debts", newDebt(start, "car")),
    setCountry(start, "CA").household,
  ])
    expect((accepted(start, edited) as string[])[0]).toBe(everywhere);
  const older = setAge(start, 1, 50);
  expect(followAccepted(start, older)).toBe(older);
  expect(accepted(start, updateItem(start, 1, "accounts", 2, { balance: 9 }))).toEqual([everywhere, inRoth, byId]);
});

it("moves a warning with the item it is about", () => {
  expect(accepted(start, removeItem(start, 1, "accounts", 1))).toEqual([everywhere, "fraction_percent@people[1].accounts[1].growth_pct", byId]);
  expect(accepted(start, removePerson(start, 0))).toEqual([everywhere, "fraction_percent@people[0].accounts[2].growth_pct", byId]);
});

it("does not accept the warning of another item when the one it was about is removed", () => {
  const one = updatePerson(start, 1, { accounts: [...(start.people[1].accounts ?? []), { kind: "roth_ira", balance: 4 }] });
  expect(accepted(one, removeItem(one, 1, "accounts", 2))).toEqual([everywhere, byId]);
  const only = accepting(start, inRoth);
  expect(followAccepted(only, removeItem(only, 1, "accounts", 2)).meta).not.toHaveProperty("accepted_warnings");
});
