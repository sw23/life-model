import { describe, expect, it } from "vitest";
import { addEvent, financed, newHousehold, setAge, setContribution, setRetirementAge, setYears, updateEvent, updatePerson } from "./edit";
import { setYearsInCanada, yearsInCanada } from "./countries/ca";
import type { Household, LifeEvent } from "./types";
import { alone, goOn, type Unfinished } from "./unfinished";

/** What is saved when the page is left with `half` typed, an edit of `before`. */
const left = (before: Household, half: Household): Unfinished => ({ before, half: alone(before, half) });
/** The household after an edit of the one that was saved. */
const later = (unfinished: Unfinished, edit: (household: Household) => Household, from = unfinished.half) => goOn(unfinished, from, edit(from)).next;

describe("an age that was half typed", () => {
  const always = newHousehold(2026, "CA"); // 35, with 17 years in Canada since 18
  const ten = setYearsInCanada(always, 0, 10);

  it("is saved without what depends on it but the birth year", () => {
    const { half } = left(ten, setAge(ten, 0, 4));
    expect(half.people[0]).toEqual({ ...ten.people[0], age: 4, birth: "2022-01" });
  });

  it("is finished later as in one edit", () => {
    for (const before of [always, ten, setAge(always, 0, 70)])
      for (const typed of [4, 47, 4.5]) expect(later(left(before, setAge(before, 0, typed)), (household) => setAge(household, 0, 46)), `${typed}`).toEqual(setAge(before, 0, 46));
  });

  it("is saved whole when it has as many digits as the one before", () => {
    expect(yearsInCanada(left(always, setAge(always, 0, 36)).half.people[0])).toBe(18);
  });

  it("can wait until something else has changed", () => {
    const unfinished = left(always, setAge(always, 0, 4));
    const spent = updatePerson(unfinished.half, 0, { spending: { amount_annual: 9 } });
    expect(goOn(unfinished, unfinished.half, spent).next).toBe(spent);
    expect(later(unfinished, (household) => setAge(household, 0, 46), spent)).toEqual(setAge(updatePerson(always, 0, { spending: { amount_annual: 9 } }), 0, 46));
    // What the visitor entered meanwhile stays.
    const own = setYearsInCanada(unfinished.half, 0, 12);
    expect(yearsInCanada(later(unfinished, (household) => setAge(household, 0, 46), own).people[0])).toBe(12);
  });

  it("is an edit like any other once it is finished, or in another household", () => {
    const unfinished = left(ten, setAge(ten, 0, 4));
    const done = setAge(always, 0, 46);
    expect(goOn(unfinished, done, setAge(done, 0, 47)).next).toEqual(setAge(done, 0, 47));
    const older = { ...unfinished.half, spec_version: 3 };
    expect(goOn(unfinished, older, setAge(older, 0, 46)).next).toEqual(setAge(older, 0, 46));
    expect(goOn(null, done, always)).toEqual({ from: done, next: always });
  });
});

it("finishes a retirement age with the savings that stop then", () => {
  const before = setContribution({ ...newHousehold(2026) }, 0, 0, 3000);
  const unfinished = left(before, setRetirementAge(before, 0, 6));
  expect(unfinished.half.people[0].contribution_plans?.[0].until_age).toBe(65);
  expect(later(unfinished, (household) => setRetirementAge(household, 0, 62))).toEqual(setRetirementAge(before, 0, 62));
});

it("finishes the price of a home with the terms of its loan", () => {
  const terms = { rate_pct: 6, term_years: 30 };
  const planned = addEvent(newHousehold(2026), "buy_home", {}) as Household;
  const { mortgage, ...home } = planned.events?.[0].home as Exclude<LifeEvent["home"], string | undefined>;
  const own = updateEvent(planned, 0, { home: { ...home, mortgage: { ...mortgage, rate_pct: 4.5, term_years: 15 } } });
  const implied = updateEvent(own, 0, { down_payment: undefined });
  const set = (change: Parameters<typeof financed>[1]) => (household: Household) => updateEvent(household, 0, financed(household.events?.[0] as LifeEvent, change, terms));
  for (const before of [own, implied]) {
    for (const change of [{ purchase_price: 3 }, { purchase_price: 350001 }, { down_payment: 7 }]) {
      const [field] = Object.keys(change);
      const whole = set({ [field]: 90000 });
      expect(later(left(before, set(change)(before)), whole)).toEqual(whole(before));
    }
  }
});

it("has nothing to say of a number that nothing depends on", () => {
  const before = newHousehold(2026);
  const half = updatePerson(before, 0, { spending: { amount_annual: 4 } });
  expect(alone(before, half)).toBe(half);
  expect(alone(before, setYears(before, { end_year: 2050 }))).toEqual(setYears(before, { end_year: 2050 }));
});
