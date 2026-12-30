import { CANADIAN_CHILD_COSTS, type Country, countryTerms, idsIn, merge, withoutUsesOf } from "./edit.ts";
import type { Account, Household, InsurancePolicy, LifeEvent, Person } from "./types";

/** What the simulator has for one country only. The rest of a household can live in either. */
const ONLY_IN: Record<Country, { accounts: string[]; events: string[]; insurance: string[]; pensions: string[] }> = {
  US: {
    accounts: ["401k", "traditional_ira", "roth_ira", "hsa", "529", "inherited_pretax", "inherited_roth", "annuity"],
    events: ["claim_social_security", "convert_to_roth", "move", "expatriate"],
    insurance: ["health", "ltc"],
    pensions: ["social_security"],
  },
  CA: {
    accounts: ["rrsp", "spousal_rrsp", "rrif", "tfsa", "fhsa", "lira", "rpp_dc"],
    events: ["convert_rrsp_to_rrif", "hbp_withdrawal", "fhsa_withdrawal", "fhsa_transfer", "move", "expatriate"],
    insurance: [],
    pensions: ["ca_cpp", "ca_oas"],
  },
};

/** What a household loses when it changes country. */
export interface Lost {
  accounts: Account[];
  insurance: InsurancePolicy[];
  events: LifeEvent[];
  /** Whether someone who could die at a random age now lives through the whole simulation. */
  randomDeaths: boolean;
}

/**
 * The household living in another country, and what it had that only the old one has. Amounts keep their numbers, in the
 * new country's currency; pensions start again from the new country's, which cannot be told from the old one's.
 */
export function setCountry(household: Household, country: Country): { household: Household; lost: Lost } {
  const old = ONLY_IN[country === "CA" ? "US" : "CA"];
  const goes = (event: LifeEvent) => {
    const { action, program, account } = event as LifeEvent & { program?: string; account?: Account | string };
    return (
      old.events.includes(action) ||
      (program !== undefined && old.pensions.includes(program)) ||
      (typeof account === "object" && account !== null && old.accounts.includes(account.kind))
    );
  };
  const accounts = household.people.flatMap(({ accounts = [] }) => accounts.filter(({ kind }) => old.accounts.includes(kind)));
  const insurance = household.people.flatMap(({ insurance = [] }) => insurance.filter(({ kind }) => old.insurance.includes(kind)));
  const { default_state: _, default_country: _country, reporting_currency: _currency, ...meta } = household.meta;
  const moved = merge<Household>(household, {
    meta: country === "US" ? meta : { ...meta, default_country: country },
    people: household.people.map((person) => inCountry(person, country)),
    events: household.events?.filter((event) => !goes(event)).map((event) => {
      const { home } = event;
      return withoutCanada(typeof home === "object" ? { ...event, home: withoutCanada(home) } : event);
    }),
    tax_elections: undefined,
    canada: undefined,
  });
  const next = withoutUsesOf(moved, idsIn([accounts, household.events?.filter(goes)]));
  const kept = new Set(next.events?.map(({ id }) => id));
  const events = (household.events ?? []).filter((event) => goes(event) || (event.id !== undefined && !kept.has(event.id)));
  const randomDeaths = country === "CA" && household.people.some(({ mortality }) => mortality === "stochastic");
  return { household: next, lost: { accounts, insurance, events, randomDeaths } };
}

/** Without the fields that only a Canadian job, home or purchase has. */
function withoutCanada<T extends object>(item: T): T {
  return merge<T & { canada?: unknown }>(item, { canada: undefined } as Partial<T & { canada?: unknown }>);
}

function inCountry(person: Person, country: Country): Person {
  const old = ONLY_IN[country === "CA" ? "US" : "CA"];
  const orNothing = <T>(items: T[] | undefined) => (items && items.length > 0 ? items : undefined);
  const canadian = country === "CA";
  return merge(person, {
    residency: undefined,
    prior_residence: undefined,
    healthcare: undefined,
    roth_conversion: undefined,
    // The simulator has no Canadian life table.
    ...(canadian && person.mortality === "stochastic" && { mortality: undefined }),
    accounts: person.accounts?.filter(({ kind }) => !old.accounts.includes(kind)),
    insurance: orNothing(person.insurance?.filter(({ kind }) => !old.insurance.includes(kind))),
    // Its fields are for a U.S. paycheck; Canada's deductions need none.
    jobs: person.jobs?.map((job) => (canadian ? merge(job, { payroll: undefined }) : withoutCanada(job))),
    housing: person.housing?.map(withoutCanada),
    children: canadian ? person.children?.map((child) => ({ ...CANADIAN_CHILD_COSTS, ...child })) : person.children,
    ...countryTerms(country, person.age),
  });
}
