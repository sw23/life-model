import { newHousehold } from "./edit";
import type { Household, Person } from "./types";

/** The person in a new household of the first version, whose browsers may still hold one. */
const FIRST = {
  id: "person_1",
  name: "Alex",
  age: 35,
  retirement_age: 65,
  spending: { amount_annual: 30000, growth_pct: "economy" },
  jobs: [{ id: "person_1_job_1", company: "Employer", salary_annual: 70000, raise_pct: "economy" }],
  accounts: [{ kind: "bank", balance: 10000 }],
  public_pensions: [{ program: "social_security", claim_age: 67, assumed_career_start_age: 22 }],
};

/** New households of earlier versions, which saved them unedited. This version does not, so the list is complete. */
function earlierPeople(startYear: number): object[] {
  const { id, name, age, accounts, public_pensions, ...rest } = FIRST;
  const second = {
    id,
    name,
    age,
    birth: `${startYear - age}-01`,
    ...rest,
    accounts: [...accounts, { kind: "brokerage", id: "person_1_brokerage", balance: 10000 }],
    savings_policy: { cash_floor: 10000, sweep_to: "person_1_brokerage" },
  };
  const healthcare = { medical_costs: true, medicare: true };
  const pension = { ...public_pensions[0], fra_from_birth_year: true };
  return [
    FIRST,
    { ...second, public_pensions },
    { ...second, healthcare, public_pensions },
    { ...second, healthcare, public_pensions: [pension] },
  ];
}

/** Whether this is a new household just as this version or an earlier one made it. */
export function isUnedited(household: Household): boolean {
  const fresh = newHousehold(household.meta.start_year);
  const text = JSON.stringify(household);
  return [fresh.people, ...earlierPeople(household.meta.start_year).map((person) => [person as Person])].some(
    (people) => JSON.stringify({ ...fresh, people }) === text,
  );
}
