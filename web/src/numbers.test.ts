import { describe, expect, it } from "vitest";
import { readNumber, showNumber } from "./numbers";

describe("reading a number", () => {
  it("takes digits, a decimal point, and the signs around an amount", () => {
    for (const money of [true, false]) {
      expect(readNumber("70000", money)).toBe(70000);
      expect(readNumber(" 6.12% ", money)).toBe(6.12);
      expect(readNumber("$1200.50", money)).toBe(1200.5);
      expect(readNumber("-10", money)).toBe(-10);
      expect(readNumber("6.", money)).toBe(6); // on the way to 6.5
    }
  });

  it("takes commas between the thousands of an amount", () => {
    expect(readNumber("70,000", true)).toBe(70000);
    expect(readNumber("$1,234,567.89", true)).toBe(1234567.89);
    expect(readNumber("-1,500", true)).toBe(-1500);
  });

  it("takes an amount whose digits were changed around its commas", () => {
    expect(readNumber("10,0000", true)).toBe(100000); // a zero more than 10,000
    expect(readNumber("1234,567", true)).toBe(1234567); // a one before 234,567
  });

  it("refuses any other comma, which may stand for a decimal point", () => {
    for (const text of ["6,5", "1200,50", "1.234,56", "10,00", "1,00,000", "0,125", "6,", ",5", "1,,000"])
      expect(readNumber(text, true), text).toBeNull();
  });

  it("refuses a point before three digits or more of an amount, which may stand between its thousands", () => {
    for (const text of ["1.000", "70.000", "$1.234", "1.0000", "1,000.500", "1.000.000", "1.000,5", "0.125", "-1.500"])
      expect(readNumber(text, true), text).toBeNull();
  });

  it("takes cents, and any decimals of what is not an amount", () => {
    for (const [text, value] of [["1000.50", 1000.5], ["1,000.5", 1000.5], ["1000.", 1000], [".5", 0.5]] as const)
      expect(readNumber(text, true), text).toBe(value);
    for (const [text, value] of [["0.125", 0.125], [" 6.125% ", 6.125], ["6.0625", 6.0625], ["1.000", 1]] as const)
      expect(readNumber(text), text).toBe(value);
  });

  it("reads what people paste or type into an amount", () => {
    const table = {
      "1,00": null,
      "1,5": null,
      "12,34,567": null,
      "70,00": null,
      "４２０００": null,
      "$1,234.56": 1234.56,
      "10,0000": 100000,
      "1,2345": 12345,
      "45 000": 45000,
      "1e5": 100000,
      "0x10": 16,
    };
    expect(Object.fromEntries(Object.keys(table).map((text) => [text, readNumber(text, true)]))).toEqual(table);
  });

  it("refuses every comma in what is not an amount: 6,125% is not 6125%", () => {
    for (const text of ["6,5", "6,125", "2,035"]) expect(readNumber(text), text).toBeNull();
  });

  it("refuses what is not a number", () => {
    for (const text of ["", " ", "$", "abc", "1.2.3", "Infinity"]) expect(readNumber(text, true), text).toBeNull();
  });
});

describe("showing a number", () => {
  it("shows a rate as it is stored", () => {
    expect([6.125, 0.0625, 7, 0, -2.5].map((value) => showNumber(value))).toEqual(["6.125", "0.0625", "7", "0", "-2.5"]);
  });

  it("shows an amount to the cent, with commas", () => {
    expect([1234567, 1234.5, 99.999].map((value) => showNumber(value, true))).toEqual(["1,234,567", "1,234.5", "100"]);
  });

  it("shows nothing for no number", () => {
    expect(showNumber(undefined)).toBe("");
  });

  it("shows what a field can read back", () => {
    for (const value of [0, 0.0625, 6.125, 1234, 2035]) expect(readNumber(showNumber(value))).toBe(value);
    for (const value of [0, 1200.5, 1234567]) expect(readNumber(showNumber(value, true), true)).toBe(value);
  });
});
