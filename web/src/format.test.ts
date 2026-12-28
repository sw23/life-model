import { expect, it } from "vitest";
import { niceTicks, yearRanges } from "./format";

it("joins neighboring years", () => {
  expect(yearRanges([2030, 2031, 2032, 2040])).toBe("2030–2032, 2040");
  expect(yearRanges([])).toBe("");
});

it("covers the data with round ticks that include zero", () => {
  expect(niceTicks(300, 950)).toEqual([0, 500, 1000]);
  expect(niceTicks(-40, 100)).toEqual([-50, 0, 50, 100]);
  expect(niceTicks(-1, 100)).toEqual([0, 50, 100]);
  expect(niceTicks(0, 0)).toEqual([0, 1]);
});
