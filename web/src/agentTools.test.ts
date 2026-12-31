import { describe, expect, it } from "vitest";
import { type AgentHost, agentTools } from "./agentTools";
import type { Engine, Finding, RunOutcome, Summary } from "./engine/types";
import { addEvent, newHousehold, updateItem, updatePerson } from "./household/edit";
import type { Household } from "./household/types";

const summary = (household: Household): Summary => ({
  years: [2026, 2027],
  final_year: 2027,
  final_net_worth: household.people[0].retirement_age * 1000,
  totals: {},
  shortfall_years: [],
  conservation_failures: [],
  yearly: [2026, 2027].map((Year) => ({
    Year,
    Income: 0,
    Taxes: 10.4,
    Spending: 0,
    Housing: 0,
    "Bank Balance": 0,
    Debt: 0,
    "Net Worth": 5000.6,
  })),
});

const error = (message: string): Finding => ({ level: "error", path: "people[0]", message, fix: null, code: "test" });

/** A page whose simulator knows a patch as {retirement_age}, and refuses to retire anyone after 100. */
function page() {
  let household = newHousehold(2026);
  const shown: Household[] = [];
  const others: Household[] = [];
  const outcome = (): RunOutcome => ({ findings: [], nominal: summary(household), real: summary(household), deaths: [] });
  const engine = {
    catalog: async () => ({ examples: [{ name: "couple", title: "", description: "" }], regions: {}, flatRates: { US: 5 }, rates: {} }),
    change: async (before, patch) => ({ household: updatePerson(before, 0, patch), findings: [] }),
    explain: async (year) => `# ${year}`,
    parse: async () => ({ household: null, findings: [error("no")] }),
    validate: async ({ people }) => (people[0].retirement_age > 100 ? [error("too late")] : []),
  } as Partial<Engine> as Engine;
  let typing = false;
  const host: AgentHost = {
    engine: () => engine,
    rates: () => ({ wage_growth: 3 }),
    isTyping: () => typing,
    household: () => household,
    replace: (next, isAnother) => {
      household = next;
      shown.push(next);
      if (isAnother) others.push(next);
    },
    outcome: async () => outcome(),
  };
  const tools = agentTools(host);
  const call = (name: string, input: Record<string, unknown> = {}, options?: { signal: AbortSignal }) =>
    tools.find((tool) => tool.name === name)?.execute(input, options);
  return { call, tools, shown, others, edit: (next: Household) => (household = next), type: (now: boolean) => (typing = now), engine };
}

describe("the tools for AI agents", () => {
  it("start a new household in the page's country, or another", async () => {
    const { call, shown } = page();
    await call("replace_household", { start_from: "new" });
    await call("replace_household", { start_from: "new", country: "CA" });
    await call("replace_household", { start_from: "new" });
    expect(shown.map(({ meta }) => meta.default_country)).toEqual([undefined, "CA", "CA"]);
    expect(await call("replace_household", { start_from: "new", country: "FR" })).toEqual({ errors: [expect.stringContaining("country must be one of US, ")] });
  });

  it("say what the household comes to", async () => {
    expect(await page().call("get_results")).toEqual({
      money: "2026 USD, without inflation",
      final_net_worth: 65000,
      taxes_paid: 21,
      years_with_unpaid_bills: "none",
      net_worth_by_year: { 2026: 5001, 2027: 5001 },
    });
  });

  it("change the household and return its new results", async () => {
    const { call, shown } = page();
    expect(await call("change_household", { patch: { retirement_age: 60 } })).toMatchObject({
      changed: true,
      final_net_worth: 60000,
    });
    expect(shown.map(({ people }) => people[0].retirement_age)).toEqual([60]);
  });

  it("tell the page when the household is another one, not this one changed", async () => {
    const { call, others } = page();
    await call("change_household", { patch: { retirement_age: 60 } });
    expect(others).toEqual([]);
    await call("replace_household", { start_from: "new" });
    expect(others).toHaveLength(1);
  });

  it("say how long a change can be undone", () => {
    for (const { name, description } of page().tools.filter(({ annotations }) => !annotations.readOnlyHint))
      expect(description, name).toContain("The user can undo it until the page is closed or reloaded.");
  });

  it("keep both of two changes made at once", async () => {
    const { call, shown } = page();
    await Promise.all([
      call("change_household", { patch: { retirement_age: 60 } }),
      call("change_household", { patch: { name: "Sam" } }),
    ]);
    expect(shown.at(-1)?.people[0]).toMatchObject({ retirement_age: 60, name: "Sam" });
  });

  it("refuse what the simulator does not accept", async () => {
    const { call, shown } = page();
    const refused = { changed: false, errors: ["people[0]: too late"] };
    expect(await call("change_household", { patch: { retirement_age: 101 } })).toEqual(refused);
    expect(await call("replace_household", { yaml: "?" })).toEqual({ changed: false, errors: ["people[0]: no"] });
    expect(shown).toEqual([]);
  });

  it("do not undo an edit that the user makes meanwhile", async () => {
    const { call, shown, edit, engine } = page();
    engine.validate = async () => {
      edit(newHousehold(2030));
      return [];
    };
    expect(await call("change_household", { patch: { retirement_age: 60 } })).toMatchObject({ changed: false });
    expect(shown).toEqual([]);
  });

  it("change nothing while the user is typing a number, and can be tried again", async () => {
    const { call, shown, type } = page();
    type(true);
    const refused = { changed: false, errors: [expect.stringContaining("The user is typing a number")] };
    expect(await call("change_household", { patch: { retirement_age: 60 } })).toEqual(refused);
    expect(await call("replace_household", { start_from: "new" })).toEqual(refused);
    expect(shown).toEqual([]);
    type(false);
    expect(await call("change_household", { patch: { retirement_age: 60 } })).toMatchObject({ changed: true });
  });

  it("keep a new salary that nobody entered at what the job would pay", async () => {
    const { call, shown, edit, engine } = page();
    const added = addEvent(newHousehold(2026), "change_job", {}, { wage_growth: 3 }) as Household;
    engine.change = async (before) => ({ household: updateItem(before, 0, "jobs", 0, { salary_annual: 120000 }), findings: [] });
    const salaryAfter = async (events: object) => {
      edit(added);
      await call("change_household", { patch: { people: {}, events } });
      return shown.at(-1)?.events?.[0].salary_annual;
    };
    expect(await salaryAfter({})).toBe(139113);
    expect(await salaryAfter({ event_1: { salary_annual: 81149 } })).toBe(81149); // what the agent says it is
  });

  it("change nothing once they are called off", async () => {
    const { call, shown } = page();
    const signal = AbortSignal.abort(new Error("called off"));
    expect(await call("change_household", { patch: { retirement_age: 60 } }, { signal })).toEqual({ errors: ["called off"] });
    expect(shown).toEqual([]);
  });

  it("return what is wrong with their input, and go on working", async () => {
    const { call } = page();
    expect(await call("explain_year", { year: 1999 })).toEqual({ errors: ["year must be a whole number from 2026 to 2027."] });
    expect(await call("change_household")).toMatchObject({ errors: [expect.stringContaining("patch must be an object")] });
    expect(await call("replace_household")).toEqual({ errors: ["Give either yaml or start_from."] });
    expect(await call("replace_household", { start_from: "x" })).toEqual({ errors: ["start_from must be new, couple."] });
    expect(await call("explain_year", { year: 2027 })).toBe("# 2027");
  });

  it("keep to the sizes that browsers recommend", () => {
    for (const { name, description } of page().tools) {
      expect(name.length).toBeLessThanOrEqual(30);
      expect(description.length).toBeLessThanOrEqual(500);
    }
  });
});
