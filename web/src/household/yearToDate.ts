import { merge } from "./base.ts";
import type { Household, Job, Person } from "./types";

/**
 * What a household that starts part-way through a year (one the simulator saved during a run) says of the months before:
 * `year_to_date` blocks, which name jobs and accounts, and the people who died in that year (`relationships.final_returns`).
 * The form does not show it, so an edit has to keep it true.
 */

type Fields = Record<string, unknown>;

const isFields = (value: unknown): value is Fields => typeof value === "object" && value !== null && !Array.isArray(value);
const listOf = (value: unknown): Fields[] => (Array.isArray(value) ? value.filter(isFields) : []);
const orNone = <T>(items: T[]): T[] | undefined => (items.length > 0 ? items : undefined);

/** Without the income that anything in `ids`, which is gone, has paid this year, and without its place among like accounts. */
export function withoutYearOf(household: Household, ids: Set<string>): Household {
  const gone = (id: unknown) => typeof id === "string" && ids.has(id);
  const without = (person: Person): Person => {
    const change: Partial<Person> = {};
    const { year_to_date: block, account_order: order } = person;
    if (isFields(block) && listOf(block.income).some(({ item }) => gone(item)))
      change.year_to_date = merge(block, { income: orNone(listOf(block.income).filter(({ item }) => !gone(item))) });
    if (Array.isArray(order) && order.some(gone)) {
      const left = order.filter((id) => !gone(id));
      change.account_order = left.length > 1 ? left : undefined;
    }
    return Object.keys(change).length > 0 ? merge(person, change) : person;
  };
  const people = household.people.map(without);
  const { canada } = household;
  if (isFields(canada) && listOf(canada.earlier_returns).some(({ housing_with }) => gone(housing_with))) {
    const returns = listOf(canada.earlier_returns).map((filed) =>
      gone(filed.housing_with) ? merge(filed, { housing_with: undefined }) : filed,
    );
    return withoutYearOf({ ...household, canada: { ...canada, earlier_returns: returns } }, ids);
  }
  const finals = listOf(household.relationships?.final_returns);
  if (finals.length === 0) return { ...household, people };
  const kept = finals
    .filter(({ settled_by }) => !gone(settled_by))
    .map((final) => merge(final, { person: without(final.person as Person), spouse: gone(final.spouse) ? undefined : final.spouse }));
  return { ...household, people, relationships: merge(household.relationships ?? {}, { final_returns: orNone(kept) }) };
}

/** Without what the employer of a removed `job` has withheld this year, unless the person has another job there. */
export function withoutTaxesOf(person: Person, job: Job): Person {
  const { year_to_date: block, jobs = [] } = person;
  if (!isFields(block) || job.company === undefined || jobs.some(({ company }) => company === job.company)) return person;
  const others = (slips: unknown) => orNone(listOf(slips).filter(({ employer }) => employer !== job.company));
  const change: Fields = {};
  if (isFields(block.us) && block.us.withheld) change.us = merge(block.us, { withheld: others(block.us.withheld) });
  if (isFields(block.canada) && block.canada.pay) change.canada = merge(block.canada, { pay: others(block.canada.pay) });
  return merge(person, { year_to_date: merge(block, change) });
}

/** The people who died in the first year, in the same month of another first year. */
export function diedIn(household: Household, year: number): Household {
  const finals = listOf(household.relationships?.final_returns);
  if (finals.length === 0) return household;
  const moved = finals.map((final) => {
    const died = String(final.died);
    const person = final.person as Person;
    return { ...final, died: `${year}${died.slice(4)}`, person: { ...person, age: person.age + year - Number(died.slice(0, 4)) } };
  });
  return { ...household, relationships: { ...household.relationships, final_returns: moved } };
}
