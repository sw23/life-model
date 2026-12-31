import { describe, expect, it } from "vitest";
import { newHousehold, priceGrowth, rateIn, setBirthMonth, timedBy } from "./edit";
import type { Economy, Household, LifeEvent } from "./types";

const usual = { wage_growth: 3, inflation: 2, scenarios: { boom: { mode: "path", inflation_pct: 4, paths: { wage_growth_pct: { 2027: 9 } } } } };
const at = (at: LifeEvent["at"]): LifeEvent => ({ action: "x", person: "person_1", at });

describe("an event's time", () => {
  const december = setBirthMonth(newHousehold(2026), 0, 12); // 35 at the start, and 36 that December

  it("is the same year by age and by year", () => {
    expect(timedBy(december, at({ year: 2031 }), "age")).toEqual({ age: 41 });
    expect(timedBy(december, at({ age: 41 }), "year")).toEqual({ year: 2031 });
    expect(timedBy(newHousehold(2026), at({ year: 2031 }), "age")).toEqual({ age: 40 });
  });

  it("keeps a month, and only what the other way of telling it takes", () => {
    expect(timedBy(december, at({ year: 2031, month: 6, day: 2 }), "age")).toEqual({ month: 6, age: 41 });
    expect(timedBy(december, at({ age: 41, person: "person_1", month: 6 }), "year")).toEqual({ month: 6, year: 2031 });
  });

  it("is not before a simulation that starts after the birthday", () => {
    const june: Household = { ...newHousehold(2026), meta: { ...newHousehold(2026).meta, start: "2026-06" } };
    expect(timedBy(june, at({ year: 2026 }), "age")).toEqual({ month: 6, age: 35 });
    expect(timedBy(june, at({ year: 2027 }), "age")).toEqual({ age: 36 });
  });
});

describe("the growth in a year", () => {
  const household = (economy?: Economy, scenario?: string): Household => {
    const { meta, ...rest } = newHousehold(2026);
    return { ...rest, meta: { ...meta, ...(scenario && { scenario }) }, ...(economy && { economy }) };
  };
  const pay = (of: Household, year = 2027) => rateIn(of, "wage_growth", year, usual);

  it("is the usual one, the household's or its scenario's", () => {
    expect(pay(household())).toBe(3);
    expect(pay(household({ wage_growth_pct: 1 }))).toBe(1);
    expect([2026, 2027].map((year) => pay(household(undefined, "boom"), year))).toEqual([3, 9]);
    expect(pay(household({ wage_growth_pct: 1 }, "boom"), 2026)).toBe(1);
    expect(pay(household({ mode: "fixed" }, "boom"))).toBe(3); // the household has no rates by year then
    expect(pay(household({ mode: "stochastic", wage_growth_pct: 1, stochastic: { wage_growth_mean_pct: 5 } }))).toBe(5);
  });

  it("is unknown in a scenario that the page has not heard of", () => {
    expect(pay(household(undefined, "toString"))).toBeUndefined();
  });

  it("raises prices year by year", () => {
    const paths = { inflation_pct: { 2027: 10 } };
    expect(priceGrowth(household({ mode: "path", paths }), 2029, usual)).toBeCloseTo(1.02 * 1.1 * 1.02);
    expect(priceGrowth(household(undefined, "boom"), 2028, usual)).toBeCloseTo(1.04 ** 2);
    expect(priceGrowth(household(undefined, "other"), 2028, usual)).toBeUndefined();
  });
});
