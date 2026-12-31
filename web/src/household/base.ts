import type { Household, Person, PersonLists, PublicPension } from "./types";

/** What every edit is made of, whether for all countries (`edit.ts`) or for one (`countries/`). */

/** `item` with `change`; a field changed to undefined is removed. */
export function merge<T extends object>(item: T, change: Partial<T>): T {
  return Object.fromEntries(Object.entries({ ...item, ...change }).filter(([, value]) => value !== undefined)) as T;
}

/** What `table` has for a name from a household, which can be any text; every object also has names such as `toString`. */
export const own = <T>(table: Record<string, T>, name: string): T | undefined =>
  Object.hasOwn(table, name) ? table[name] : undefined;

export const replaceAt = <T>(items: T[], index: number, item: T): T[] => items.map((old, i) => (i === index ? item : old));
export const removeAt = <T>(items: T[], index: number): T[] => items.filter((_, i) => i !== index);

/** Every id in `value`, however deep. Ids are unique across a household. */
export function idsIn(value: unknown, found = new Set<string>()): Set<string> {
  if (Array.isArray(value)) for (const item of value) idsIn(item, found);
  else if (value !== null && typeof value === "object") {
    for (const [field, item] of Object.entries(value)) {
      if (field === "id" && typeof item === "string") found.add(item);
      else idsIn(item, found);
    }
  }
  return found;
}

/** The first of `prefix_1`, `prefix_2`, ... that nothing in the household uses. */
export function freeId(household: Household, prefix: string): string {
  const used = idsIn(household);
  let n = 1;
  while (used.has(`${prefix}_${n}`)) n++;
  return `${prefix}_${n}`;
}

export function updatePerson(household: Household, index: number, change: Partial<Person>): Household {
  return { ...household, people: replaceAt(household.people, index, merge(household.people[index], change)) };
}

export const pensionOf = ({ public_pensions }: Person, program: string) =>
  public_pensions?.find((item) => item.program === program);

/** `person` with a change to a pension; unchanged without that pension. */
export function changePension(person: Person, program: string, change: Partial<PublicPension>): Person {
  if (!pensionOf(person, program)) return person;
  return {
    ...person,
    public_pensions: person.public_pensions?.map((item) => (item.program === program ? merge(item, change) : item)),
  };
}

export const withPension = (person: Person, pension: PublicPension): Person => ({
  ...person,
  public_pensions: [...(person.public_pensions ?? []), pension],
});

export function addItem<L extends keyof PersonLists>(
  household: Household,
  index: number,
  list: L,
  item: PersonLists[L],
): Household {
  const items = [...(household.people[index][list] ?? []), item];
  return updatePerson(household, index, { [list]: items } as Partial<Person>);
}

export function updateItem<L extends keyof PersonLists>(
  household: Household,
  index: number,
  list: L,
  position: number,
  change: Partial<PersonLists[L]>,
): Household {
  const items = (household.people[index][list] ?? []) as PersonLists[L][];
  const changed = replaceAt(items, position, merge(items[position], change));
  return updatePerson(household, index, { [list]: changed } as Partial<Person>);
}
