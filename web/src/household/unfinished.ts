import { downPayment, financed, setAge, setRetirementAge, updateEvent, updatePerson } from "./edit";
import { same } from "../history";
import type { Household, Housing, LifeEvent, Person } from "./types";

/**
 * A number that was being typed when the page was left, and may be only half there. Every text typed in a field is an edit of
 * the household before it (see `NumberField`), and that is so on the next visit too: finishing the number must give what typing
 * it in one go would have, whatever half of it would mean for what depends on it.
 */
export interface Unfinished {
  /** The household before the number was typed. */
  before: Household;
  /** The one that was saved with what there was of it. */
  half: Household;
}

/** A number that other fields depend on. */
interface Leading<Item> {
  read(item: Item): number | undefined;
  /** The edit of the form, which changes what depends on it. */
  set(household: Household, index: number, value: number): Household;
  /** The number without what depends on it. */
  put(household: Household, index: number, value: number): Household;
}

const eventAt = (household: Household, index: number) => household.events?.[index] as LifeEvent;
const homeOf = ({ action, home }: LifeEvent) => (action === "buy_home" && typeof home === "object" ? home : undefined);
/** The terms of a loan where there was none. */
const TERMS = { rate_pct: 6, term_years: 30 };

const OF_PEOPLE: Leading<Person>[] = [
  {
    read: ({ age }) => age,
    set: setAge,
    // The birth year only says the age in another way.
    put: (household, index, age) => updatePerson(household, index, { age, birth: setAge(household, index, age).people[index].birth }),
  },
  {
    read: ({ retirement_age }) => retirement_age,
    set: setRetirementAge,
    put: (household, index, retirement_age) => updatePerson(household, index, { retirement_age }),
  },
];
const OF_EVENTS: Leading<LifeEvent>[] = [
  {
    read: (event) => homeOf(event)?.purchase_price,
    set: (household, index, purchase_price) => updateEvent(household, index, financed(eventAt(household, index), { purchase_price }, TERMS)),
    put: (household, index, purchase_price) => {
      const event = eventAt(household, index);
      return updateEvent(household, index, { down_payment: downPayment(event), home: { ...(homeOf(event) as Housing), purchase_price } });
    },
  },
  {
    read: (event) => homeOf(event) && event.down_payment,
    set: (household, index, down_payment) => updateEvent(household, index, financed(eventAt(household, index), { down_payment }, TERMS)),
    put: (household, index, down_payment) => updateEvent(household, index, { down_payment }),
  },
];

/** An item of a list where it is in another version of the list, by its id or else its place. */
function twinIn<T>(items: unknown, item: T, position: number): T | undefined {
  if (!Array.isArray(items)) return undefined;
  const { id } = (item ?? {}) as { id?: unknown };
  return id === undefined ? items[position] : items.find((other) => other?.id === id);
}

/** A number with its value in two versions of a household, by a function that reads it in any. */
interface Change {
  was: number | undefined;
  is: number;
  in(household: Household): { index: number; value: number | undefined } | undefined;
  leading: Leading<never>;
}

/** The number on which others depend that differs between two versions of a household. */
function changeBetween(before: Household, after: Household): Change | undefined {
  const find = <Item extends Person | LifeEvent>(all: Leading<Item>[], list: (household: Household) => Item[]): Change | undefined => {
    for (const [position, item] of list(after).entries()) {
      const old = twinIn(list(before), item, position);
      for (const leading of old ? all : []) {
        const [was, is] = [leading.read(old as Item), leading.read(item)];
        if (is === undefined || is === was) continue;
        const within = (household: Household) => {
          const there = twinIn(list(household), item, position);
          return there && { index: list(household).indexOf(there), value: leading.read(there) };
        };
        return { was, is, in: within, leading };
      }
    }
    return undefined;
  };
  return find(OF_PEOPLE, ({ people }) => people) ?? find(OF_EVENTS, ({ events = [] }) => events);
}

/** Whether a number on which others depend has changed. */
export const hasLeadingChange = (before: Household, after: Household) => changeBetween(before, after) !== undefined;

/**
 * `after`, an edit of `before` by a number that is being typed, to save when the page is left: without what depends on the number
 * if that has fewer digits than the last one, since it is then likely to be half typed.
 */
export function alone(before: Household, after: Household): Household {
  const change = changeBetween(before, after);
  if (!change || change.was === undefined || String(change.is).length >= String(change.was).length) return after;
  return change.leading.put(before, change.in(before)?.index as number, change.is);
}

/** `now` with everything that is still as it was in `half` as it was in `before`. */
function undone(before: unknown, half: unknown, now: unknown): unknown {
  if (same(now, half)) return before;
  if ([before, half, now].some((value) => typeof value !== "object" || value === null)) return now;
  if (Array.isArray(now)) return now.map((item, i) => undone(twinIn(before, item, i), twinIn(half, item, i), item));
  const [old, saved] = [before, half] as Record<string, unknown>[];
  const fields = new Set([...Object.keys(old), ...Object.keys(now as object)]);
  return Object.fromEntries(
    [...fields].flatMap((field) => {
      const value = undone(old[field], saved[field], (now as Record<string, unknown>)[field]);
      return value === undefined ? [] : [[field, value]];
    }),
  );
}

/** `household` as it would be without the half typed number, which it still has; null when it has not. */
export function withoutHalf({ before, half }: Unfinished, household: Household): Household | null {
  const change = changeBetween(before, half);
  if (!change || before.spec_version !== household.spec_version || change.in(household)?.value !== change.is) return null;
  return undone(before, half, household) as Household;
}

/** `next`, an edit of `household`, or where that finishes the half typed number the edit of the household before it; and the
 * household that it is an edit of. */
export function goOn(unfinished: Unfinished | null, household: Household, next: Household): { from: Household; next: Household } {
  const from = unfinished && withoutHalf(unfinished, household);
  const change = unfinished && changeBetween(unfinished.before, unfinished.half);
  const value = change?.in(next)?.value;
  const index = from && change?.in(from)?.index;
  if (!from || !change || value === undefined || value === change.is || typeof index !== "number") return { from: household, next };
  return { from, next: change.leading.set(from, index, value) };
}
