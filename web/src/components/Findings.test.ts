import { describe, expect, it } from "vitest";
import bridge from "../engine/bridge.py?raw";
import type { Finding } from "../engine/types";
import { textOf } from "./findingText";

const finding = (code: string, more: Partial<Finding> = {}): Finding => {
  return { level: "warning", path: "events[0].at", message: "Raw text", fix: null, code, ...more };
};
const shown = (one: Finding) => Object.values(textOf(one)).filter(Boolean).join(" ");

describe("what the page says of a finding", () => {
  it("is the simulator's text and advice where the page has none", () => {
    expect(shown(finding("x", { fix: "Do this." }))).toBe("Raw text. Do this. events[0].at");
  });

  it("names what the finding is about", () => {
    expect(shown(finding("event_after_end", { details: { year: "2150", end: "2076" } }))).toBe(
      "An event in 2150 comes after the last year, 2076, so it does not happen. Change when it happens, or the last year under Household.",
    );
    expect(shown(finding("spouses_in_different_regions", { details: { region: "CA" } }))).toContain("in one of them: CA.");
    const missed = finding("supplement_not_paid", { details: { names: "Pat", benefit: "a supplement" } });
    expect(shown(missed)).toContain("Pat may have an income low enough for a supplement.");
  });

  it("is never the text of a warning made while the simulator runs", () => {
    const [, table] = bridge.match(/^_CODES = \{\n(.*?)^\}/ms) ?? [];
    const patterns = [...table.matchAll(/^    "(\w+)": ((?:.|\n(?!    "))*)/gm)];
    expect(patterns.length).toBeGreaterThan(2);
    for (const [, code, pattern] of [...patterns, ["", "run", ""]]) {
      if (code === "event_out_of_run") continue; // the bridge leaves it out
      const names = [...pattern.matchAll(/\?P<(\w+)>/g)].map(([, name]) => name);
      const text = shown(finding(code, { path: "economy.x_pct", details: Object.fromEntries(names.map((name) => [name, `<${name}>`])) }));
      expect(text, code).not.toMatch(/Raw text|\{|  /);
      for (const name of names) expect(text, code).toContain(`<${name}>`);
    }
  });

  it("is the simulator's when that has changed and no longer gives what the page's text names", () => {
    expect(shown(finding("no_bank_account", { path: "people[0].accounts" }))).toBe(
      "Raw text. Add a bank account under Accounts, for pay to go into and bills to come out of.",
    );
    expect(shown(finding("ss_claim_too_early", { message: "claim_age is low", fix: "raise it", path: "x" }))).toBe("claim_age is low. Raise it. x");
  });

  it("names the field that a percentage is in", () => {
    const low = finding("fraction_percent", { path: "economy.equity_return_pct", details: { value: "0.5", meant: "50" } });
    expect(shown(low)).toBe("A percentage, “Investments”, is only 0.5%. If you meant 50%, enter 50. If 0.5% is right, leave it.");
  });
});
