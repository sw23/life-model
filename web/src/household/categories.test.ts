import { describe, expect, it } from "vitest";
import { setCountry } from "./country";
import { newHousehold, updatePerson } from "./edit";

describe("spending categories when the country changes", () => {
  it("keeps the ones whose names are also a country's fields: the names are someone's own words", () => {
    const cases = [
      { from: "US", to: "CA", names: ["healthcare", "payroll", "marketplace", "pmi", "travel"] },
      { from: "CA", to: "US", names: ["canada", "municipality", "travel"] },
    ] as const;
    for (const { from, to, names } of cases) {
      const categories = Object.fromEntries(names.map((name, index) => [name, { amount_annual: 1000 * (index + 1) }]));
      const start = newHousehold(2026, from);
      const spending = { ...start.people[0].spending, amount_annual: 40000, categories };
      const { household } = setCountry(updatePerson(start, 0, { spending }), to);
      expect(household.people[0].spending?.categories, `${from} to ${to}`).toEqual(categories);
    }
  });
});
