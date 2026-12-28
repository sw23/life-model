import { expect, it } from "vitest";
import type { YearRow } from "./engine/types";
import { lastYearLived, ruinYear } from "./outlook";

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

it("finds the last year lived when everyone dies", () => {
  const deaths = [2031, 2032].map((year) => ({ year, message: "" }));
  const spending = (amounts: number[], yearly: YearRow[]) => yearly.map((row, i) => ({ ...row, Spending: amounts[i] }));
  expect(lastYearLived(spending([1, 1, 1, 0], rows(5, 5, 0, 0)), deaths)).toBe(2031);
  expect(lastYearLived(spending([1, 1, 1, 1], rows(5, 5, 0, 0)), deaths)).toBeNull(); // someone still spends
  expect(lastYearLived(spending([1, 1, 1, 1], rows(5, 5, 5, 5)), deaths)).toBeNull();
  expect(lastYearLived(rows(5, 0), [])).toBeNull();
});
