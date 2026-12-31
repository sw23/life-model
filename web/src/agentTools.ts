import type { Engine, Finding, RunOutcome } from "./engine/types";
import { yearRanges } from "./format";
import { COUNTRIES, COUNTRY_CODES, householdCountry, isCountry } from "./household/countries";
import { followPay, newHousehold, type UsualRates } from "./household/edit";
import type { Household, LifeEvent } from "./household/types";
import { ruinYear } from "./outlook";

/** What the tools need from the page. */
export interface AgentHost {
  engine(): Engine;
  /** The household on the page. */
  household(): Household;
  /** The usual growth rates. */
  rates(): UsualRates;
  /** Whether the user is in the middle of a number, which the household on the page has half of. */
  isTyping(): boolean;
  /** Show `household` on the page: the one there with a change, or another one. */
  replace(household: Household, isAnother: boolean): void;
  /** What the household on the page comes to, once that has been simulated. */
  outcome(): Promise<RunOutcome>;
}

/** A WebMCP tool: see https://developer.chrome.com/docs/ai/webmcp/imperative-api. */
export interface AgentTool {
  name: string;
  title: string;
  description: string;
  inputSchema: { type: "object"; properties: Record<string, object>; required?: string[] };
  annotations: { readOnlyHint?: boolean; consequentialHint?: boolean; untrustedContentHint?: boolean };
  execute(input: Record<string, unknown>, options?: { signal?: AbortSignal }): Promise<unknown>;
}

/** A household file can come from someone else, and its names and notes are in what these return. */
const READS_HOUSEHOLD = { readOnlyHint: true, untrustedContentHint: true };

const describe = ({ path, message, fix }: Finding) => `${path ? `${path}: ` : ""}${message}${fix ? ` ${fix}` : ""}`;

const CAN_UNDO = "The user can undo it until the page is closed or reloaded.";

const errorsIn = (findings: Finding[]) => findings.filter(({ level }) => level === "error").map(describe);

/** Which events, by their ids in a merge patch, it gives a new salary. */
function setsPayOf({ events }: { events?: unknown }): (event: LifeEvent) => boolean {
  const changes = (events ?? {}) as Record<string, { salary_annual?: unknown } | null | undefined>;
  return ({ id }) => id !== undefined && Object.hasOwn(changes, id) && changes[id]?.salary_annual !== undefined;
}

/** What an agent needs from a run, in the first year's money. */
function report({ real, findings, deaths }: RunOutcome): object {
  if (!real) return { errors: errorsIn(findings) };
  const { yearly, shortfall_years, conservation_failures, currency = "USD" } = real;
  const runsOut = ruinYear(real);
  const assumptions = findings.map(describe);
  return {
    money: `${real.years[0]} ${currency}, without inflation`,
    final_net_worth: Math.round(real.final_net_worth),
    taxes_paid: Math.round(yearly.reduce((total, { Taxes }) => total + Taxes, 0)),
    years_with_unpaid_bills: yearRanges(shortfall_years) || "none",
    ...(runsOut !== null && { money_runs_out_in: runsOut }),
    ...(deaths.length > 0 && { deaths: deaths.map(({ year, message }) => `${message} (${year})`) }),
    ...(assumptions.length > 0 && { assumptions_to_check: assumptions }),
    ...(conservation_failures.length > 0 && { simulator_bug_in: conservation_failures }),
    net_worth_by_year: Object.fromEntries(yearly.map((row) => [row.Year, Math.round(row["Net Worth"])])),
  };
}

/** The tools the page offers to an AI agent in the browser. Changes go through the same checks as the form's. */
export function agentTools(host: AgentHost): AgentTool[] {
  /** Show a household that the simulator accepts, and say what it comes to. */
  const show = async (before: Household, next: Household, isAnother: boolean, signal?: AbortSignal): Promise<object> => {
    const errors = errorsIn(await host.engine().validate(next));
    if (errors.length > 0) return { changed: false, errors };
    if (host.household() !== before)
      return { changed: false, errors: ["The household was edited on the page meanwhile. Read it again first."] };
    if (host.isTyping())
      return {
        changed: false,
        errors: ["The user is typing a number on the page. Try again once they have left its field."],
      };
    signal?.throwIfAborted();
    host.replace(next, isAnother);
    return { changed: true, ...report(await host.outcome()) };
  };

  const tools: AgentTool[] = [
    {
      name: "get_household",
      title: "Read the household",
      description:
        "Read the household on the page as YAML: its people, jobs, accounts, debts, housing, planned events and growth rates. " +
        "Rates are percentages (4.5 is 4.5%), and amounts are a year or a month as each field says.",
      inputSchema: { type: "object", properties: {} },
      annotations: READS_HOUSEHOLD,
      execute: async () => {
        await host.outcome().catch(() => {}); // so that an older one is in today's format; it can be read anyway
        return { yaml: await host.engine().toYaml(host.household()) };
      },
    },
    {
      name: "get_results",
      title: "Read the results",
      description:
        "Read what the simulation of the household on the page comes to: net worth by year, taxes, years with unpaid " +
        "bills, and assumptions worth checking with the user.",
      inputSchema: { type: "object", properties: {} },
      annotations: READS_HOUSEHOLD,
      execute: async () => report(await host.outcome()),
    },
    {
      name: "explain_year",
      title: "Explain a year",
      description:
        "Explain one simulated year in markdown: income by source, bills and how they were paid, taxes, the change in " +
        "net worth, and events. Its amounts are in that year's own money.",
      inputSchema: {
        type: "object",
        properties: { year: { type: "integer", description: "A year of the simulation, such as 2035." } },
        required: ["year"],
      },
      annotations: READS_HOUSEHOLD,
      execute: async ({ year }) => {
        const { nominal, findings } = await host.outcome();
        if (!nominal) return { errors: errorsIn(findings) };
        const [first, last] = nominal.years;
        if (typeof year !== "number" || !Number.isInteger(year) || year < first || year > last)
          throw new Error(`year must be a whole number from ${first} to ${last}.`);
        return host.engine().explain(year);
      },
    },
    {
      name: "get_household_format",
      title: "Read the household format",
      description:
        "Look up the fields of a household before changing it. Without a section, lists the top-level fields and all " +
        "section names, such as Person, CarLoan or BuyHomeEvent; with one, lists its fields.",
      inputSchema: {
        type: "object",
        properties: { section: { type: "string", description: "A section name, such as Person." } },
      },
      annotations: { readOnlyHint: true },
      execute: async ({ section }) =>
        host.engine().householdFormat(typeof section === "string" && section !== "" ? section : undefined),
    },
    {
      name: "change_household",
      title: "Change the household",
      description:
        "Change the household on the page with a JSON merge patch, and return the new results. Name list items by id, " +
        'as in {"people": {"person_1": {"retirement_age": 62}}}; add to a list with a key ending in +, as in ' +
        '{"events+": [...]}; remove with null. An invalid change is refused with the reasons. ' +
        `${CAN_UNDO} ` +
        "Use amounts the user has given.",
      inputSchema: {
        type: "object",
        properties: { patch: { type: "object", description: "The JSON merge patch." } },
        required: ["patch"],
      },
      annotations: { untrustedContentHint: true },
      execute: async ({ patch }, { signal } = {}) => {
        if (patch === null || typeof patch !== "object" || Array.isArray(patch))
          throw new Error("patch must be an object, such as {\"people\": {\"person_1\": {\"retirement_age\": 62}}}.");
        await host.outcome().catch(() => {});
        const before = host.household();
        const { household, findings } = await host.engine().change(before, patch);
        if (!household) return { changed: false, errors: errorsIn(findings) };
        return show(before, followPay(before, household, host.rates(), setsPayOf(patch)), false, signal);
      },
    },
    {
      name: "replace_household",
      title: "Start from another household",
      description:
        "Replace the whole household on the page, and return the new results. Give a new one as YAML, or start from a " +
        `simple new household or an example. ${CAN_UNDO}`,
      inputSchema: {
        type: "object",
        properties: {
          yaml: { type: "string", description: "The new household, as YAML or JSON text." },
          start_from: { type: "string", description: "Instead of yaml: new, or an example such as married_homeowners." },
          country: {
            type: "string",
            enum: COUNTRY_CODES,
            description: `Where a new household lives: ${COUNTRY_CODES.map((code) => `${code} for ${COUNTRIES[code].inText}`).join(", ")}. The page's country unless given.`,
          },
        },
      },
      annotations: { consequentialHint: true, untrustedContentHint: true },
      execute: async ({ yaml, start_from, country }, { signal } = {}) => {
        if ((yaml === undefined) === (start_from === undefined)) throw new Error("Give either yaml or start_from.");
        await host.outcome().catch(() => {});
        const before = host.household();
        if (yaml !== undefined) {
          const { household, findings } = await host.engine().parse(String(yaml));
          return household ? show(before, household, true, signal) : { changed: false, errors: errorsIn(findings) };
        }
        if (country !== undefined && !isCountry(country)) throw new Error(`country must be one of ${COUNTRY_CODES.join(", ")}.`);
        if (start_from === "new")
          return show(before, newHousehold(new Date().getFullYear(), country ?? householdCountry(before)), true, signal);
        const names = (await host.engine().catalog()).examples.map(({ name }) => name);
        if (!names.includes(String(start_from))) throw new Error(`start_from must be new, ${names.join(", ")}.`);
        return show(before, await host.engine().example(String(start_from)), true, signal);
      },
    },
  ];
  return oneAtATime(tools);
}

/**
 * Each tool call waits for the one before, so that two changes made at once are both kept. What goes wrong is
 * returned: a browser does not pass on the message of an error that a tool throws.
 */
function oneAtATime(tools: AgentTool[]): AgentTool[] {
  let last: Promise<unknown> = Promise.resolve();
  return tools.map((tool) => ({
    ...tool,
    execute: (input, options) => {
      const call = last.then(async () => {
        try {
          options?.signal?.throwIfAborted();
          return await tool.execute(input ?? {}, options);
        } catch (error) {
          return { errors: [(error as Error).message] };
        }
      });
      last = call;
      return call;
    },
  }));
}
