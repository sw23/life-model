import type { Account, Household, Housing, Job, LifeEvent, Marriage, Person, PersonLists } from "./types";

/** Edits to a household. Each returns a new one and leaves its argument alone. */

// The amounts below are picked so that a new household can afford any one of the things it can add.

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
    spending: { amount_annual: 30000, growth_pct: "economy" },
    jobs: [newJob(`${id}_job_1`)],
    accounts: [{ kind: "bank", balance: 10000 }],
    // Without this they would pay Social Security tax and never get a benefit.
    public_pensions: [{ program: "social_security", claim_age: 67, assumed_career_start_age: 22 }],
  };
}

export function newJob(id: string): Job {
  return { id, company: "Employer", salary_annual: 70000, raise_pct: "economy" };
}

export function newHome(id: string): Housing {
  return {
    kind: "home",
    id,
    name: "Home",
    purchase_price: 300000,
    mortgage: { balance: 180000, rate_pct: 6, remaining_months: 300 },
    expenses: newHomeExpenses(),
  };
}

function newHomeExpenses() {
  return {
    property_tax_pct: 1,
    insurance_pct: 0.5,
    maintenance_annual: 3000,
    maintenance_growth_pct: "economy",
    hoa_growth_pct: "economy",
  };
}

export function newRental(id: string): Housing {
  return { kind: "rental", id, name: "Apartment", rent_monthly: 1500, rent_growth_pct: "economy" };
}

/** `item` with `change`; a field changed to undefined is removed. */
export function merge<T extends object>(item: T, change: Partial<T>): T {
  return Object.fromEntries(Object.entries({ ...item, ...change }).filter(([, value]) => value !== undefined)) as T;
}

const replaceAt = <T>(items: T[], index: number, item: T): T[] => items.map((old, i) => (i === index ? item : old));
const removeAt = <T>(items: T[], index: number): T[] => items.filter((_, i) => i !== index);

/** Every id in `value`, however deep. Ids are unique across a household. */
function idsIn(value: unknown, found = new Set<string>()): Set<string> {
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

/** Remove a person, their marriage and the events that depend on them. */
export function removePerson(household: Household, index: number): Household {
  const person = household.people[index];
  const next = withoutEventsNaming(household, idsIn(person));
  return setMarriages(
    { ...next, people: removeAt(next.people, index) },
    (next.relationships?.marriages ?? []).filter(({ spouses }) => !spouses.includes(person.id)),
  );
}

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

/**
 * Remove an item and the events that depend on it. A removed job's 401(k) keeps its balance and stops its
 * contributions; a removed child's 529 plan keeps its balance and has no beneficiary.
 */
export function removeItem(household: Household, index: number, list: keyof PersonLists, position: number): Household {
  const items = (household.people[index][list] ?? []) as PersonLists[typeof list][];
  const ids = idsIn(items[position]);
  const next = updatePerson(withoutEventsNaming(household, ids), index, {
    [list]: removeAt(items, position),
  } as Partial<Person>);
  const gone = (id: unknown) => typeof id === "string" && ids.has(id);
  const people = next.people.map((person) => {
    if (!person.accounts?.some(({ job, beneficiary }) => gone(job) || gone(beneficiary))) return person;
    const accounts = person.accounts.map((account) => {
      if (gone(account.beneficiary)) return merge(account, { beneficiary: undefined });
      if (!gone(account.job)) return account;
      const { kind, id, pretax_balance, roth_balance, growth_pct } = account;
      return merge<Account>({ kind }, { id, pretax_balance, roth_balance, growth_pct });
    });
    return { ...person, accounts };
  });
  return { ...next, people };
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

function setMarriages(household: Household, marriages: Marriage[]): Household {
  const relationships = merge(household.relationships ?? {}, { marriages: marriages.length > 0 ? marriages : undefined });
  return merge(household, { relationships: Object.keys(relationships).length > 0 ? relationships : undefined });
}

/** Give every job, home and rental an id, so that an event can name it. */
function withIds(household: Household): Household {
  let next = household;
  household.people.forEach((person, index) => {
    for (const list of ["jobs", "housing"] as const) {
      (person[list] ?? []).forEach((item, position) => {
        // Only a 401(k) or an employee's job can be named; a business has no use for an id.
        if (item.id === undefined && item.kind !== "self_employed")
          next = updateItem(next, index, list, position, { id: freeId(next, `${person.id}_${list === "jobs" ? "job" : "home"}`) });
      });
    }
  });
  return next;
}

export interface Named {
  id: string;
  label: string;
}

/** The homes or rentals an event can end: the ones people have, and the ones earlier events bring. */
export function housingChoices(household: Household, kind: "home" | "rental"): Named[] {
  const owned = household.people.flatMap((person) => person.housing ?? []);
  const planned = (household.events ?? []).flatMap(({ home, rental }) =>
    [home, rental].filter((item): item is Housing => typeof item === "object" && item !== null),
  );
  return [...owned, ...planned].flatMap((item) =>
    item.kind === kind && item.id !== undefined ? [{ id: item.id, label: item.name ?? item.id }] : [],
  );
}

export function jobChoices(person: Person | undefined): Named[] {
  return (person?.jobs ?? []).flatMap((job) =>
    job.id !== undefined && job.kind !== "self_employed" ? [{ id: job.id, label: job.company ?? job.id }] : [],
  );
}

/** Events the form can add and edit. The rest are shown, and edited as text. */
export const EVENT_ACTIONS = {
  one_time_expense: "One-time expense",
  recurring_expense: "Yearly expense",
  change_spending: "Spending changes",
  change_job: "Salary changes or job ends",
  buy_home: "Buy a home",
  sell_home: "Sell a home",
  start_rental: "Start renting",
  end_rental: "Stop renting",
  move: "Move to another state",
} as const;
export type EventAction = keyof typeof EVENT_ACTIONS;

/** The household with a new event, or the reason there cannot be one. */
export function addEvent(original: Household, action: EventAction, defaultState: string): Household | string {
  const household = withIds(original);
  const { people, meta } = household;
  const worker = people.find((person) => jobChoices(person).length > 0);
  const homes = housingChoices(household, "home");
  const rentals = housingChoices(household, "rental");
  if (action === "change_job" && !worker) return "Add a job first.";
  if (action === "sell_home" && homes.length === 0) return "Add a home first.";
  if (action === "end_rental" && rentals.length === 0) return "Add a rental first.";

  const details: Record<EventAction, () => Partial<LifeEvent>> = {
    one_time_expense: () => ({ amount: 10000 }),
    recurring_expense: () => ({ amount_annual: 5000 }),
    change_spending: () => ({ change_pct: -10 }),
    change_job: () => {
      const job = jobChoices(worker)[0].id;
      const { salary_annual = 0 } = worker?.jobs?.find(({ id }) => id === job) ?? {};
      return { person: worker?.id, job, salary_annual };
    },
    buy_home: () => ({
      home: {
        kind: "home",
        id: freeId(household, "home"),
        name: "New home",
        purchase_price: 300000,
        down_payment: 60000,
        mortgage: { original_amount: 240000, rate_pct: 6, term_years: 30 },
        expenses: newHomeExpenses(),
      },
    }),
    sell_home: () => ({ home: homes[0].id }),
    start_rental: () => ({ rental: newRental(freeId(household, "rental")) }),
    end_rental: () => ({ rental: rentals[0].id }),
    move: () => ({ state: defaultState }),
  };
  const event: LifeEvent = {
    id: freeId(household, "event"),
    at: { year: meta.start_year + 5 },
    person: people[0].id,
    action,
    ...details[action](),
  };
  return { ...household, events: [...(household.events ?? []), event] };
}

export function updateEvent(household: Household, position: number, change: Partial<LifeEvent>): Household {
  const events = household.events ?? [];
  return { ...household, events: replaceAt(events, position, merge(events[position], change)) };
}

/** Remove an event and the events that depend on it: timed after it, or about a home it buys. */
export function removeEvent(household: Household, position: number): Household {
  const events = household.events ?? [];
  return withoutEventsNaming(setEvents(household, removeAt(events, position)), idsIn(events[position]));
}

function setEvents(household: Household, events: LifeEvent[]): Household {
  return merge(household, { events: events.length > 0 ? events : undefined });
}

/** Without the events that name any of `ids`, or anything that those events would have brought. */
function withoutEventsNaming(household: Household, ids: Set<string>): Household {
  const gone = new Set(ids);
  let kept = household.events ?? [];
  for (;;) {
    const dropped = kept.filter((event) => namesAny(event, gone));
    if (dropped.length === 0) return household.events ? setEvents(household, kept) : household;
    idsIn(dropped, gone);
    kept = kept.filter((event) => !dropped.includes(event));
  }
}

/** Fields of an event that hold prose or something's own id, not a reference. */
const NOT_REFERENCES = new Set(["id", "name", "action", "kind", "company"]);

function namesAny(value: unknown, ids: Set<string>): boolean {
  if (typeof value === "string") return ids.has(value);
  if (Array.isArray(value)) return value.some((item) => namesAny(item, ids));
  if (value === null || typeof value !== "object") return false;
  return Object.entries(value).some(([field, item]) => !NOT_REFERENCES.has(field) && namesAny(item, ids));
}
