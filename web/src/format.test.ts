import { expect, it } from "vitest";
import { compactMoney, money, niceTicks, yearRanges } from "./format";

it("joins neighboring years", () => {
  expect(yearRanges([2030, 2031, 2032, 2040])).toBe("2030–2032, 2040");
  expect(yearRanges([])).toBe("");
});

it("shortens money, without cents", () => {
  expect([112.6, 0, -450.2, 1250, 2530628].map((value) => compactMoney(value))).toEqual(["$113", "$0", "-$450", "$1.3K", "$2.5M"]);
});

it("covers the data with round ticks that include zero", () => {
  expect(niceTicks(300, 950)).toEqual([0, 500, 1000]);
  expect(niceTicks(-40, 100)).toEqual([-50, 0, 50, 100]);
  expect(niceTicks(-1, 100)).toEqual([0, 50, 100]);
  expect(niceTicks(0, 0)).toEqual([0, 1]);
});

it("has no minus sign before an amount that rounds to zero", () => {
  expect([-0.4, -0, -0.6, 0.4].map((value) => money(value))).toEqual(["$0", "$0", "-$1", "$0"]);
  expect([-0.4, -1200].map((value) => compactMoney(value))).toEqual(["$0", "-$1.2K"]);
});
