import { expect, it } from "vitest";
import type { Finding } from "../engine/types";
import { LABELS, textOf } from "./findingText";

const sources = Object.values(import.meta.glob<string>("./*.tsx", { query: "?raw", import: "default", eager: true })).join("\n");
const finding = (code: string, path: string, details?: Record<string, string>, more: Partial<Finding> = {}): Finding => {
  return { level: "warning", path, message: "Raw text", fix: null, code, details, ...more };
};
const shown = (one: Finding) => Object.values(textOf(one)).filter(Boolean).join(" ");

it("calls a percentage what the form does, and says what it would be as a share", () => {
  const match = (value: string, meant: string) => shown(finding("fraction_percent", "people[0].accounts[2].match_tiers[0].match_pct", { value, meant }));
  expect(match("1.5", "150")).toBe("A percentage, “Employer adds”, is only 1.5%. If you meant 150%, enter 150. If 1.5% is right, leave it.");
  expect(match("1", "100")).toContain("If you meant 100%, enter 100.");
  expect(shown(finding("fraction_percent", "economy.stochastic.equity_mean_pct", { value: "0.07", meant: "7" }))).toContain("“Investments”, is only 0.07%");
});

it("has the names of the form's own fields", () => {
  const rates = Object.keys(LABELS).filter((name) => name.startsWith("equity"));
  expect(rates).toEqual(["equity_return_pct", "equity_mean_pct"]);
  for (const name of ["match_pct", "up_to_pay_pct", "pretax_contrib_pct", "roth_contrib_pct", "rate_pct", "property_tax_pct", "insurance_pct", "change_pct"])
    expect(sources, name).toMatch(new RegExp(`label="${LABELS[name]}[" ]`));
  for (const said of ["Saves each year", "Employer adds", "Pre-tax savings", "Roth savings", "Retires at"]) expect(sources).toContain(`label="${said}"`);
});

it("names an employer's match that adds nothing, and leaves other fields without a use to the text", () => {
  expect(shown(finding("unused_field", "people[0].accounts[2].match_tiers"))).toMatch(/“Employer adds” is a share of what .* Fill in “Pre-tax savings”/);
  const other = finding("unused_field", "people[0].debts[0].payment_monthly", undefined, { message: "payment_monthly is not used", fix: "leave it out" });
  expect(shown(other)).toBe("payment_monthly is not used. Leave it out. people[0].debts[0].payment_monthly");
});

it("calls events what the list of them does", () => {
  const order = (event: string, source: string) => textOf(finding("event_order", "events[1].home", { event, source })).message;
  expect(order("sell_home", "buy_home")).toBe("“Sell a home” comes before “Buy a home”, so what it is about does not exist yet.");
  expect(order("Our move", "add_account")).toContain("“Our move” comes before “Add account”");
  // One that a person's own account or plan is about, which only text can make, has no two events to name.
  expect(textOf(finding("event_order", "people[0].savings_policy.sweep_to", {}, { fix: "list the account" }))).toEqual({
    message: "Raw text.",
    advice: "List the account.",
    path: "people[0].savings_policy.sweep_to",
  });
});

it("names the account whose savings are over", () => {
  const over = finding("contribution_plan_never_runs", "people[0].contribution_plans[0].until_age", { name: "Alex", account_kind: "roth_ira" });
  expect(shown(over)).toContain("Nothing goes into Alex's Roth IRA");
});

it("ends each sentence of the simulator's", () => {
  const said = (message: string, fix: string | null = null) => shown(finding("x", "", undefined, { message, fix }));
  expect(said("no 'x'")).toBe("No 'x'.");
  expect(said("a (b)", "do it")).toBe("A (b). Do it.");
  for (const done of ["Is it?", "It is.", "It is “so.”"]) expect(said(done)).toBe(done);
});

it("has a stand-in for a name that was emptied", () => {
  const said = (code: string, details: Record<string, string>) => textOf(finding(code, "people[0]", details)).message;
  expect(said("no_health_coverage", { name: "", gaps: "no health coverage" })).toBe("Unnamed retires before Medicare, and the household has no health coverage.");
  expect(said("unmarried_adults", { names: ", Sam, " })).toMatch(/^Unnamed, Sam, Unnamed are not married/);
  expect(said("default_child_costs", { child: "", parent: "", costs: "9" })).toBe("Unnamed costs what is typical, on top of Unnamed's yearly spending: 9.");
  expect(said("opening_room_not_given", { account: "'s RRSP", known: "nothing" })).toMatch(/^Unnamed's RRSP has no room/);
  expect(said("earlier_returns_not_given", { whose: "'s for 2025; 's for 2025" })).toMatch(/: Unnamed's for 2025; Unnamed's for 2025\.$/);
  expect(said("unmarried_adults", { names: ", " })).toMatch(/^Unnamed, Unnamed are not married/);
  expect(said("unmarried_adults", { names: "Alex, Sam" })).toMatch(/^Alex, Sam are/);
  expect(said("no_health_coverage", { name: "Alex" })).toBe("Raw text.");
});
