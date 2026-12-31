import { describe, expect, it } from "vitest";
import bridge from "../engine/bridge.py?raw";
import type { Finding } from "../engine/types";
import { textOf } from "./Findings";

const finding = (code: string, more: Partial<Finding> = {}): Finding => {
  return { level: "warning", path: "events[0].at", message: "Raw text", fix: null, code, ...more };
};
const shown = (one: Finding) => Object.values(textOf(one)).filter(Boolean).join(" ");

describe("what the page says of a finding", () => {
  it("is the simulator's text and advice where the page has none", () => {
    expect(shown(finding("x", { fix: "Do this." }))).toBe("Raw text Do this. events[0].at");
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
      const text = shown(finding(code, { path: "", details: Object.fromEntries(names.map((name) => [name, `<${name}>`])) }));
      expect(text, code).not.toMatch(/Raw text|\{|  /);
      for (const name of names) expect(text, code).toContain(`<${name}>`);
    }
  });
});
