import type { Account, Household, Job, LifeEvent, Person } from "./types";

/** Edits to a household. Each returns a new one and leaves its argument alone. */

export function newHousehold(startYear: number): Household {
  return {
    spec_version: 2,
    meta: { name: "My household", start_year: startYear, end_year: startYear + 50 },
    people: [newPerson("person_1", "Alex")],
  };
}

function newPerson(id: string, name: string): Person {
  return {
    id,
    name,
    age: 35,
    retirement_age: 65,
    spending: { amount_annual: 36000, growth_pct: "economy" },
    jobs: [newJob(`${id}_job_1`)],
    accounts: [newAccount("bank")],
    // Without this they would pay Social Security tax and never get a benefit.
    public_pensions: [{ program: "social_security", claim_age: 67, assumed_career_start_age: 22 }],
  };
}

function newJob(id: string): Job {
  return { id, company: "Employer", salary_annual: 70000, raise_pct: "economy" };
}

export const ADDABLE_ACCOUNTS = ["bank", "brokerage", "traditional_ira", "roth_ira"] as const;

function newAccount(kind: string): Account {
  return { kind, balance: 10000 };
}

/** The first of `prefix_1`, `prefix_2`, ... that no person, job, account or event uses. */
function freeId(household: Household, prefix: string): string {
  const used = new Set<unknown>();
  for (const person of household.people) {
    used.add(person.id);
    for (const item of [...(person.jobs ?? []), ...(person.accounts ?? [])]) used.add(item.id);
  }
  for (const event of household.events ?? []) used.add(event.id);
  let n = 1;
  while (used.has(`${prefix}_${n}`)) n++;
  return `${prefix}_${n}`;
}

export function updatePerson(household: Household, index: number, change: Partial<Person>): Household {
  return {
    ...household,
    people: household.people.map((person, i) => (i === index ? { ...person, ...change } : person)),
  };
}

/** Set an age, moving the birth year with it: the simulator rejects an age that disagrees with the birth month. */
export function setAge(household: Household, index: number, age: number): Household {
  const { birth, age: before } = household.people[index];
  const change: Partial<Person> = { age };
  const parts = birth?.match(/^(\d{4})(-.*)$/);
  if (parts) change.birth = `${Number(parts[1]) - (age - before)}${parts[2]}`;
  return updatePerson(household, index, change);
}

export function addPerson(household: Household): Household {
  const id = freeId(household, "person");
  return { ...household, people: [...household.people, newPerson(id, `Person ${household.people.length + 1}`)] };
}

/** Remove a person, their marriage and the events that name them. */
export function removePerson(household: Household, index: number): Household {
  const person = household.people[index];
  const gone = [person, ...(person.jobs ?? []), ...(person.accounts ?? [])];
  const next = withoutEventsNaming(household, gone);
  next.people = next.people.filter((_, i) => i !== index);
  return setMarriages(
    next,
    (next.relationships?.marriages ?? []).filter(({ spouses }) => !spouses.includes(person.id)),
  );
}

export function addJob(household: Household, index: number): Household {
  const person = household.people[index];
  return updatePerson(household, index, { jobs: [...(person.jobs ?? []), newJob(freeId(household, `${person.id}_job`))] });
}

export function updateJob(household: Household, index: number, job: number, change: Partial<Job>): Household {
  const jobs = (household.people[index].jobs ?? []).map((item, i) => (i === job ? { ...item, ...change } : item));
  return updatePerson(household, index, { jobs });
}

/** Remove a job and the events that name it. A 401(k) from it keeps its balance and stops its contributions. */
export function removeJob(household: Household, index: number, job: number): Household {
  const person = household.people[index];
  const removed = (person.jobs ?? [])[job];
  const accounts = person.accounts?.map((account) => {
    if (removed.id === undefined || account.job !== removed.id) return account;
    const { kind, id, pretax_balance, roth_balance, growth_pct } = account;
    return dropUndefined({ kind, id, pretax_balance, roth_balance, growth_pct }) as Account;
  });
  const jobs = (person.jobs ?? []).filter((_, i) => i !== job);
  const change: Partial<Person> = accounts ? { jobs, accounts } : { jobs };
  return updatePerson(withoutEventsNaming(household, [removed]), index, change);
}

export function addAccount(household: Household, index: number, kind: string): Household {
  const accounts = [...(household.people[index].accounts ?? []), newAccount(kind)];
  return updatePerson(household, index, { accounts });
}

export function updateAccount(household: Household, index: number, account: number, change: Partial<Account>): Household {
  const accounts = (household.people[index].accounts ?? []).map((item, i) =>
    i === account ? { ...item, ...change } : item,
  );
  return updatePerson(household, index, { accounts });
}

/** Remove an account and the events that name it. */
export function removeAccount(household: Household, index: number, account: number): Household {
  const accounts = household.people[index].accounts ?? [];
  return updatePerson(withoutEventsNaming(household, [accounts[account]]), index, {
    accounts: accounts.filter((_, i) => i !== account),
  });
}

export function areMarried(household: Household, a: string, b: string): boolean {
  return (household.relationships?.marriages ?? []).some(({ spouses }) => spouses.includes(a) && spouses.includes(b));
}

export function setMarried(household: Household, a: string, b: string, married: boolean): Household {
  const others = (household.relationships?.marriages ?? []).filter(
    ({ spouses }) => !(spouses.includes(a) && spouses.includes(b)),
  );
  return setMarriages(household, married ? [...others, { spouses: [a, b] }] : others);
}

function setMarriages(household: Household, marriages: { spouses: string[] }[]): Household {
  const { relationships, ...rest } = household;
  if (marriages.length > 0) return { ...rest, relationships: { ...relationships, marriages } } as Household;
  const { marriages: _, ...others } = relationships ?? {};
  return (Object.keys(others).length > 0 ? { ...rest, relationships: others } : rest) as Household;
}

/** Without the events that name any of `items` by id, or that are timed relative to one of those events. */
function withoutEventsNaming(household: Household, items: { id?: string }[]): Household {
  const ids = new Set(items.map(({ id }) => id).filter((id) => id !== undefined));
  let kept: LifeEvent[] = household.events ?? [];
  const removedEvents = new Set<string>();
  for (;;) {
    const next = kept.filter((event) => {
      const after = event.at?.relative?.after;
      return !namesAny(event, ids) && !(after !== undefined && removedEvents.has(after));
    });
    for (const event of kept) if (!next.includes(event) && event.id !== undefined) removedEvents.add(event.id);
    if (next.length === kept.length) break;
    kept = next;
  }
  if (household.events === undefined) return { ...household };
  const { events: _, ...rest } = household;
  return (kept.length > 0 ? { ...rest, events: kept } : rest) as Household;
}

/** Fields of an event that hold prose or its own id, not a reference. */
const NOT_REFERENCES = new Set(["id", "name", "action", "kind", "company"]);

function namesAny(value: unknown, ids: Set<string>): boolean {
  if (typeof value === "string") return ids.has(value);
  if (Array.isArray(value)) return value.some((item) => namesAny(item, ids));
  if (value === null || typeof value !== "object") return false;
  return Object.entries(value).some(([field, item]) => !NOT_REFERENCES.has(field) && namesAny(item, ids));
}

function dropUndefined(value: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(value).filter(([, item]) => item !== undefined));
}
