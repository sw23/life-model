import { expect, it } from "vitest";
import { canCompare, compare, type Side } from "./comparison";
import type { Summary, YearRow } from "./engine/types";

/** A side with a net worth for each year from 2030, and taxes of 100 a year. */
const side = (netWorths: number[], shortfall_years: number[] = [], currency?: string): Side => {
  const yearly = netWorths.map((worth, i) => ({ Year: 2030 + i, "Net Worth": worth, Taxes: 100 }) as YearRow);
  return { summary: { years: [2030, 2029 + yearly.length], shortfall_years, currency, yearly } as unknown as Summary, deaths: [] };
};
const difference = (before: Side, now: Side) =>
  Object.fromEntries(compare(before, now).map((row) => [row.label, [row.before, row.now, row.difference]]));

it("shows both sides to the dollar, and what changed", () => {
  expect(difference(side([10, 1_732_850.4]), side([10, 1_654_203.2]))).toEqual({
    "Net worth in 2031": ["$1,732,850", "$1,654,203", "-$78,647"],
    "Highest net worth": ["$1,732,850", "$1,654,203", "-$78,647"],
    "Taxes paid, 2030–2031": ["$200", "$200", "No change"],
    "Years with unpaid bills": ["0", "0", "No change"],
  });
});

it("compares amounts up to the last year that both have", () => {
  const rows = difference(side([5, 6, 7, 8]), side([5, -1, -2, -3], [2031, 2032, 2033]));
  expect(rows["Net worth in 2031"]).toEqual(["$6", "-$1", "-$7"]);
  expect(rows["Taxes paid, 2030–2031"][2]).toBe("No change");
  expect(rows["Years with unpaid bills"]).toEqual(["0", "3", "+3"]);
  expect(rows["Money runs out"]).toEqual(["Never", "2031", "Only now"]);
});

it("says how much sooner or later the money runs out", () => {
  const [early, late] = [side([5, -1, -2, -3], [2031, 2032, 2033]), side([5, 4, 3, -3], [2033])];
  expect(difference(early, late)["Money runs out"]).toEqual(["2031", "2033", "2 years later"]);
  expect(difference(late, early)["Money runs out"][2]).toBe("2 years sooner");
  expect(difference(late, side([5, 4, 3, 2]))["Money runs out"][2]).toBe("Only before");
});

it("does not compare different money", () => {
  const { summary } = side([1, 2]);
  expect(canCompare(summary, side([1, 2, 3]).summary)).toBe(true);
  expect(canCompare(summary, { ...summary, years: [2031, 2032] })).toBe(false);
  expect(canCompare(summary, side([1, 2], [], "CAD").summary)).toBe(false);
});
