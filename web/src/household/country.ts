import { idsIn, merge, own } from "./base.ts";
import type { CountryForm } from "./countries/form";
import { accountKind, COUNTRIES, COUNTRY_CODES, type Country, DEFAULT_COUNTRY, termsIn } from "./countries/index.ts";
import { recordsLost, withoutUsesOf } from "./links.ts";
import type { Account, Household, InsurancePolicy, LifeEvent, Person } from "./types";

/** What a household loses when it changes country. */
export interface Lost {
  accounts: Account[];
  insurance: InsurancePolicy[];
  events: LifeEvent[];
  /** What to call the records, such as estimated tax payments, that were for the taxes of one country. */
  records: string[];
  /** Whether someone who could die at a random age now lives through the whole simulation. */
  randomDeaths: boolean;
  /** Whether a pension that was to be paid at once, or reduced for a spouse by a life table, is now paid each month as it is. */
  lumpSums: boolean;
  /** Whether lots that it keeps had tax figures of the old country. */
  lotFigures: boolean;
}

type Owned = "pensions" | "events" | "insurance" | "fields";

/** What `others` have and `home` does not. What none of them claims, a household keeps wherever it lives. */
export function foreignTo(home: CountryForm, others: CountryForm[]) {
  const only = (list: Owned) => others.flatMap((form) => form[list]).filter((name) => !home[list].includes(name));
  return {
    pensions: only("pensions"),
    events: only("events"),
    insurance: only("insurance"),
    fields: only("fields"),
    values: Object.assign({}, ...others.map(({ values }) => values)) as CountryForm["values"],
    isAccount: ({ kind }: Account) =>
      (!Object.hasOwn(home.accounts, kind) && others.some(({ accounts }) => Object.hasOwn(accounts, kind))) ||
      (!home.lifeTable && accountKind(kind)?.needsLifeTable === true),
  };
}
type Foreign = ReturnType<typeof foreignTo>;

/**
 * The household living in another country, and what it had that the simulator does not have there. Amounts keep their
 * numbers, in the new country's currency; public pensions start again, since one country's do not tell another's.
 */
export function setCountry(household: Household, country: Country): { household: Household; lost: Lost } {
  const others = COUNTRY_CODES.filter((code) => code !== country).map((code) => COUNTRIES[code]);
  const foreign = foreignTo(COUNTRIES[country], others);
  const goes = ({ action, program, account }: LifeEvent) =>
    // A move names a region of the old country.
    action === "move" ||
    foreign.events.includes(action) ||
    (typeof program === "string" && foreign.pensions.includes(program)) ||
    (typeof account === "object" && account !== null && foreign.isAccount(account as Account));
  const accounts = household.people.flatMap(({ accounts = [] }) => accounts.filter(foreign.isAccount));
  const insurance = household.people.flatMap(({ insurance = [] }) => insurance.filter(({ kind }) => foreign.insurance.includes(kind)));
  const { default_state: _, default_country: _country, reporting_currency: _currency, ...rest } = household.meta;
  const meta = country === DEFAULT_COUNTRY ? rest : { ...rest, default_country: country };
  const moved = merge<Household>(without(household, foreign.fields), {
    meta,
    people: household.people.map((person) => ({
      ...(withoutTerms(inCountry(person, country, foreign), foreign) as Person),
      ...termsIn(meta, country, person.age),
    })),
    events: household.events
      ?.filter((event) => !goes(event))
      .map((event) => withoutTerms(withParts(event, (part) => without(part, PLACE)), foreign) as LifeEvent),
    // Each is a choice on one country's tax return.
    tax_elections: undefined,
  });
  const next = withoutUsesOf(moved, idsIn([accounts, household.events?.filter(goes)]));
  const kept = new Set(next.events?.map(({ id }) => id));
  const events = (household.events ?? []).filter((event) => goes(event) || (event.id !== undefined && !kept.has(event.id)));
  const randomDeaths = !COUNTRIES[country].lifeTable && household.people.some(({ mortality }) => mortality === "stochastic");
  const lumpSums = !COUNTRIES[country].lifeTable && household.people.some(({ accounts = [] }) => accounts.some(needsLifeTable));
  const lotFigures = household.people.some(({ accounts: held = [] }) =>
    held.some((item) => !foreign.isAccount(item) && Array.isArray(item.lots) && item.lots.some((lot: object) => foreign.fields.some((field) => field in lot))),
  );
  return {
    household: next,
    lost: { accounts, insurance, events, records: recordsLost(household, next), randomDeaths, lumpSums, lotFigures },
  };
}

const without = <T extends object>(item: T, fields: string[]): T =>
  merge(item, Object.fromEntries(fields.map((field) => [field, undefined])) as Partial<T>);

/** A part of a household without the fields and the values that only other countries' rules know, however deep. */
function withoutTerms(part: unknown, foreign: Foreign): unknown {
  if (Array.isArray(part)) return part.map((item) => withoutTerms(item, foreign));
  if (typeof part !== "object" || part === null) return part;
  const kept = Object.entries(part).filter(([field]) => !foreign.fields.includes(field));
  return Object.fromEntries(
    // (The names of someone's spending categories are their own words.)
    kept.map(([field, value]) => [field, field === "categories" ? value : typeof value === "string" ? own(own(foreign.values, field) ?? {}, value) ?? value : withoutTerms(value, foreign)]),
  );
}

/** Where an item is and its currency, when a household says so. Without them, an item is where its owner lives. */
const PLACE = ["country", "currency"];

/** An event with `change` made to what it brings, such as a home. */
const withParts = (event: LifeEvent, change: (part: object) => object): LifeEvent => ({
  ...event,
  ...Object.fromEntries(
    Object.entries(event).flatMap(([field, part]) =>
      typeof part === "object" && part !== null && !Array.isArray(part) ? [[field, change(part)]] : [],
    ),
  ),
});

const needsLifeTable = ({ lump_sum_option, survivor_reduction_pct }: Account) =>
  lump_sum_option === true || survivor_reduction_pct === "actuarial";

/** A pension paid as it is each month, without what is worked out from a life table. */
const PAID_MONTHLY: Partial<Account> = {
  lump_sum_option: undefined,
  lump_sum_amount: undefined,
  lump_sum_rate_pct: undefined,
  rollover_account: undefined,
  survivor_reduction_pct: undefined,
};

/** What someone's returns from before the simulation leave, without other countries' part. */
function historyIn({ tax_history = {} }: Person, foreign: Foreign): Person["tax_history"] {
  const kept = without(tax_history, foreign.fields);
  return Object.keys(kept).length > 0 ? kept : undefined;
}

/** A person without what only other countries have, and where they and what they have were. */
function inCountry(person: Person, country: Country, foreign: Foreign): Person {
  const { childCosts, lifeTable }: CountryForm = COUNTRIES[country];
  const here = <T extends object>(item: T) => without(item, [...foreign.fields, ...PLACE]);
  const account = (item: Account) =>
    Array.isArray(item.lots) ? { ...here(item), lots: item.lots.map((lot: object) => without(lot, foreign.fields)) } : here(item);
  const insurance = person.insurance?.filter(({ kind }) => !foreign.insurance.includes(kind)).map(here);
  return merge(without(person, foreign.fields), {
    residency: undefined,
    tax_history: historyIn(person, foreign),
    prior_residence: undefined,
    public_pensions: undefined,
    ...(!lifeTable && person.mortality === "stochastic" && { mortality: undefined }),
    accounts: person.accounts
      ?.filter((item) => !foreign.isAccount(item))
      .map((item) => account(!lifeTable && needsLifeTable(item) ? merge(item, PAID_MONTHLY) : item)),
    insurance: insurance?.length ? insurance : undefined,
    jobs: person.jobs?.map(here),
    debts: person.debts?.map(here),
    housing: person.housing?.map(here),
    children: person.children?.map((child) => ({ ...childCosts, ...child })),
  });
}
