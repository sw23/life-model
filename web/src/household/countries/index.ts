import { own } from "../base.ts";
import type { Household, Meta, Person, Residence } from "../types";
import { CA } from "./ca.ts";
import type { AccountKind, CountryForm } from "./form";
import { US } from "./us.ts";

/** The countries the form knows, by the simulator's code for each. */
export const COUNTRIES = { US, CA } satisfies Record<string, CountryForm>;
export type Country = keyof typeof COUNTRIES;
export const COUNTRY_CODES = Object.keys(COUNTRIES) as Country[];

/** Where the simulator has people live when a household does not say. */
export const DEFAULT_COUNTRY: Country = "US";

export const isCountry = (code: unknown): code is Country => typeof code === "string" && Object.hasOwn(COUNTRIES, code);

/** What the form knows about a country; undefined for one it does not know. */
export const formOf = (code: string | undefined): CountryForm | undefined => (isCountry(code) ? COUNTRIES[code] : undefined);

/** The account kinds that every country has. */
export const COMMON_ACCOUNTS: Record<string, AccountKind> = {
  bank: { name: "Bank account", start: { balance: 10000 } },
  brokerage: { name: "Brokerage account", start: { balance: 10000 } },
  pension: { name: "Pension" },
  annuity: { name: "Annuity", needsLifeTable: true },
  trust: { name: "Trust" },
  daf: { name: "Donor-advised fund" },
  fixed_income: { name: "Fixed income" },
  cash_reserve: { name: "Cash reserve" },
};

const ALL_ACCOUNTS: Record<string, AccountKind | undefined> = Object.assign(
  {},
  ...COUNTRY_CODES.map((code) => COUNTRIES[code].accounts),
  COMMON_ACCOUNTS,
);

export const accountKind = (kind: string): AccountKind | undefined => own(ALL_ACCOUNTS, kind);
export const accountName = (kind: string): string => accountKind(kind)?.name ?? kind;

/** The accounts the form can add for someone in a country. */
export function accountChoices(country: string): Record<string, string> {
  const kinds = Object.entries({ ...COMMON_ACCOUNTS, ...formOf(country)?.accounts });
  return Object.fromEntries(kinds.flatMap(([kind, { name, start }]) => (start ? [[kind, name]] : [])));
}

/** The country and region that a residence or a move names. A region's field tells its country when nothing else does. */
export function placeOf(place: { country?: string; [field: string]: unknown }): { country?: string; region?: string } {
  const country = place.country ?? COUNTRY_CODES.find((code) => place[COUNTRIES[code].region.field] !== undefined);
  const region = place[formOf(country)?.region.field ?? ""];
  return { country, region: typeof region === "string" ? region : undefined };
}

/** The code of the country a person lives in when the simulation starts. */
export function countryOf({ meta }: Household, person: Person): string {
  const first = (person.residency ?? []).find(({ from }) => from === undefined);
  return (first && placeOf(first).country) ?? meta.default_country ?? DEFAULT_COUNTRY;
}

/** The country everyone starts in, if it is one the form knows. */
export function householdCountry(household: Household): Country | undefined {
  const [first, ...others] = new Set(household.people.map((person) => countryOf(household, person)));
  return others.length === 0 && isCountry(first) ? first : undefined;
}

/** A residence for the whole simulation; undefined when the simulator would assume it. */
export function residencyIn(meta: Meta, country: string, region: string | undefined): Residence[] | undefined {
  const assumed = country === DEFAULT_COUNTRY && (meta.default_country ?? DEFAULT_COUNTRY) === DEFAULT_COUNTRY;
  if (assumed && !region) return undefined;
  return [{ ...(!assumed && { country }), ...(region && { [formOf(country)?.region.field ?? ""]: region }) }];
}

/** What someone new to a country has because they live there. */
export function termsIn(meta: Meta, country: Country, age: number): Partial<Person> {
  const { region, terms }: CountryForm = COUNTRIES[country];
  const residency = residencyIn(meta, country, region.start);
  return { ...(residency && { residency }), ...terms(age) };
}

/** `after`, an edit of `before`, with what each country derives from it changed to match. */
export const followed = (before: Person, after: Person): Person =>
  COUNTRY_CODES.reduce((person, code) => COUNTRIES[code].follow(before, person), after);
