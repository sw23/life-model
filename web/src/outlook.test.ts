import { expect, it } from "vitest";
import type { YearRow } from "./engine/types";
import { ruinYear } from "./outlook";

const rows = (...netWorths: number[]) => netWorths.map((worth, i) => ({ Year: 2030 + i, "Net Worth": worth }) as YearRow);

it("finds the first of the years of unpaid bills that never end", () => {
  expect(ruinYear({ yearly: rows(5, -1, -2, -3), shortfall_years: [2031, 2032, 2033] })).toBe(2031);
});

it("counts the years after everyone has died", () => {
  expect(ruinYear({ yearly: rows(5, -1, -2, 0), shortfall_years: [2031, 2032] })).toBe(2031);
});

it("does not count a shortfall that the household recovers from", () => {
  expect(ruinYear({ yearly: rows(5, -1, 3, 4), shortfall_years: [2031] })).toBeNull();
  expect(ruinYear({ yearly: rows(5, -1, 3, -4), shortfall_years: [2031, 2033] })).toBe(2033);
  expect(ruinYear({ yearly: rows(5, 0), shortfall_years: [] })).toBeNull();
});
