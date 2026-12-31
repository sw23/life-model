import { changePension, pensionOf, updatePerson, withPension } from "../base.ts";
import type { Household, Person } from "../types";
import type { CountryForm } from "./form";

const CPP = "ca_cpp";
const OAS = "ca_oas";

const ROOM_SOURCE = "Their room is in the CRA's My Account. Later years add what the law allows.";

export const CA: CountryForm = {
  name: "Canada",
  inText: "Canada",
  currency: { code: "CAD", name: "Canadian dollars", symbol: "$" },
  region: { field: "province", name: "province", label: "Province", start: "ON" },
  terms: (age) => ({
    prior_residence: [{ country: "CA", years: adultYears(age) }],
    public_pensions: [
      { program: CPP, claim_age: 65, statement_at_65_monthly: 1000 },
      { program: OAS, claim_age: 65 },
    ],
  }),
  childCosts: { cost_override_annual: 12000, college_cost_annual: 10000 },
  homeFees: "Condo fees",
  lifeTable: false,
  accounts: {
    // By the end of the year they turn 71, an RRSP has to be a RRIF.
    rrsp: {
      name: "RRSP",
      start: { country: "CA", balance: 10000 },
      yearly: { until: 71 },
      room: { unset: "None", source: ROOM_SOURCE },
    },
    tfsa: {
      name: "TFSA",
      start: { country: "CA", balance: 10000 },
      yearly: {},
      room: { unset: "The year's limit", source: ROOM_SOURCE },
    },
    rrif: { name: "RRIF", start: { country: "CA", balance: 10000 } },
    spousal_rrsp: { name: "Spousal RRSP" },
    fhsa: { name: "FHSA" },
    lira: { name: "LIRA" },
    rpp_dc: { name: "Workplace pension plan" },
  },
  pensions: [CPP, OAS],
  events: ["convert_rrsp_to_rrif", "hbp_withdrawal", "fhsa_withdrawal", "fhsa_transfer"],
  insurance: [],
  fields: ["canada", "municipality", "first_time_buyer", "last_lived_in_own_home"],
  values: {},
  follow(before, after) {
    if (after.age === before.age) return after;
    const older = withAdultYears(before, after);
    // Only an amount changes its name with age.
    return collectsCanadaPension(older) === collectsCanadaPension(before) ? older : withCanadaPension(older);
  },
};

export const canadaPension = (person: Person) => pensionOf(person, CPP);
export const oldAgeSecurity = (person: Person) => pensionOf(person, OAS);

/** Whether someone claimed the Canada Pension Plan before the simulation. */
export function collectsCanadaPension(person: Person): boolean {
  const claimed = canadaPension(person)?.claim_age;
  return claimed !== undefined && person.age > claimed;
}

/** What the Canada Pension Plan pays a month: now, or by the statement at 65. */
export function canadaPensionAmount(person: Person): number | undefined {
  const pension = canadaPension(person);
  return pension?.pension_paid_monthly ?? pension?.statement_at_65_monthly;
}

/** `person` with a CPP amount under the name it goes by: the simulator refuses one paid before it is claimed. */
function withCanadaPension(person: Person, monthly = canadaPensionAmount(person)): Person {
  if (monthly === undefined) return person;
  const paid = collectsCanadaPension(person);
  return changePension(person, CPP, {
    pension_paid_monthly: paid ? monthly : undefined,
    statement_at_65_monthly: paid ? undefined : monthly,
    // These go with one of the two.
    earnings_history: undefined,
    children_raised: undefined,
    ...(!paid && { post_retirement_paid_monthly: undefined }),
  });
}

/** Set the monthly CPP pension. Without one there is nothing to pay it on, so the pension goes. */
export function setCanadaPension(household: Household, index: number, monthly: number | undefined): Household {
  const person = household.people[index];
  if (monthly !== undefined) {
    const claimed = canadaPension(person) ? person : withPension(person, { program: CPP, claim_age: 65 });
    return updatePerson(household, index, withCanadaPension(claimed, monthly));
  }
  const others = (person.public_pensions ?? []).filter(({ program }) => program !== CPP);
  return updatePerson(household, index, { public_pensions: others.length > 0 ? others : undefined });
}

export function setCanadaPensionAge(household: Household, index: number, claim_age: number): Household {
  return updatePerson(household, index, withCanadaPension(changePension(household.people[index], CPP, { claim_age })));
}

export function setOldAgeSecurityAge(household: Household, index: number, claim_age: number): Household {
  const person = household.people[index];
  const claimed = oldAgeSecurity(person)
    ? changePension(person, OAS, { claim_age })
    : withPension(person, { program: OAS, claim_age });
  return updatePerson(household, index, claimed);
}

/** The most years someone can have lived anywhere since they were 18, of which the simulator takes up to 100. */
export const adultYears = (age: number) => Math.min(100, Math.max(0, age - 18));

export const yearsInCanada = ({ prior_residence }: Person) => prior_residence?.find(({ country }) => country === "CA")?.years;

export function setYearsInCanada(household: Household, index: number, years: number): Household {
  return updatePerson(household, index, withYearsInCanada(household.people[index], years));
}

function withYearsInCanada(person: Person, years: number): Person {
  const others = (person.prior_residence ?? []).filter(({ country }) => country !== "CA");
  return { ...person, prior_residence: [...others, { country: "CA", years }] };
}

/** `after` with the years in Canada of someone who has always lived there, or no more than they can have. */
function withAdultYears(before: Person, after: Person): Person {
  const years = yearsInCanada(before);
  const most = adultYears(after.age);
  return years !== undefined && (years === adultYears(before.age) || years > most) ? withYearsInCanada(after, most) : after;
}
