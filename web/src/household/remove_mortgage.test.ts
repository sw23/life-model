import { expect, it } from "vitest";
import { newHome, newHousehold, removeMortgage, updatePerson } from "./edit";
import type { Household, LifeEvent } from "./types";

const at = { year: 2030 };
const event = (id: string, action: string, more: Partial<LifeEvent>): LifeEvent => ({ id, person: "person_1", action, at, ...more });
const start: Household = {
  ...updatePerson(newHousehold(2026), 0, { housing: [newHome("home"), newHome("cabin")], debts: [{ kind: "heloc", id: "line", home: "home" }, { kind: "car", id: "car" }] }),
  events: [
    event("again", "refinance", { debt: "home" }),
    event("early", "prepay_mortgage", { home: "home" }),
    event("later", "one_time_expense", { at: { relative: { after: "again", years: 1 } }, amount: 9 }),
    event("cabin", "refinance", { debt: "cabin" }),
    event("car", "refinance", { debt: "car" }),
    event("draw", "heloc_draw", { heloc: "line" }),
    event("sale", "sell_home", { home: "home" }),
  ],
};

it("takes what was planned for a mortgage with it, and nothing else about the home", () => {
  const notes: string[] = [];
  const next = removeMortgage(start, 0, 0, notes);
  const { mortgage: _, ...home } = newHome("home");
  expect(next.people[0].housing).toEqual([home, newHome("cabin")]);
  expect(next.people[0].debts).toEqual(start.people[0].debts);
  expect(next.events?.map(({ id }) => id)).toEqual(["cabin", "car", "draw", "sale"]);
  expect(notes).toEqual(["3 events that depended on it went too."]);
});

it("says nothing when nothing was planned for it", () => {
  const notes: string[] = [];
  expect(removeMortgage({ ...start, events: start.events?.slice(3) }, 0, 0, notes).events).toEqual(start.events?.slice(3));
  const plain = updatePerson(newHousehold(2026), 0, { housing: [{ kind: "home" }] });
  expect(removeMortgage(plain, 0, 0, notes)).toEqual(plain);
  expect(notes).toEqual([]);
});
