import type { Household, Person } from "./types";

/**
 * A household can accept a warning of the simulator at one place: `meta.accepted_warnings` has `code@path` for it, with the
 * position of each item in its list, or its id. An edit that removes, adds or hands on items moves others, whose warnings must
 * not change places.
 */

type Items = unknown[];
const isItem = (value: unknown): value is { id?: unknown; joint?: unknown } => typeof value === "object" && value !== null;

/** The parts of a path: a name, or what is in brackets. */
const PARTS = /(\w+)|\[([^\]]*)\]/g;
const OF_A_PERSON = /^people\[([^\]]*)\]\.(\w+)\[([^\]]*)\](.*)$/;

const withId = (items: Items, id: string) => items.findIndex((item) => isItem(item) && item.id === id);
/** The position that a path means in a list, by id or as it is; -1 when nothing is there. */
function placeIn(items: Items, key: string): number {
  const found = withId(items, key);
  return found < 0 && /^\d+$/.test(key) && Number(key) < items.length ? Number(key) : found;
}

/** An account without what changes of it when a couple's accounts become one person's. */
const contents = (item: unknown) =>
  JSON.stringify(isItem(item) ? { ...item, joint: undefined, community_property: undefined, primary: undefined } : item);

/** Where `item` is after an edit that has not changed it, or by its id; -1 when that does not tell. */
const sameIn = (after: Items, item: unknown) =>
  after.findIndex((other) => other === item || (isItem(item) && item.id !== undefined && isItem(other) && other.id === item.id));

/** Where the item at `position` is after an edit, which may have changed it; -1 when it is gone, or cannot be told. */
function movedTo(before: Items, after: Items, position: number): number {
  const item = before[position];
  const found = sameIn(after, item);
  if (found >= 0 || (isItem(item) && item.id !== undefined)) return found;
  if (after.length === before.length) return position;
  // What a person gets, such as a spouse's account, comes before their own: those that are alike keep their order from the end.
  const alike = (items: Items) => items.flatMap((other, i) => (contents(other) === contents(item) ? [i] : []));
  const old = alike(before);
  const left = alike(after).filter((i) => !before.includes(after[i]));
  return left[left.length - (old.length - old.indexOf(position))] ?? -1;
}

/** The rest of a path, from `old` before an edit to `next` after it; null when what it led to is gone. */
function followed(old: unknown, next: unknown, path: string): string | null {
  let isGone = false;
  const moved = path.replace(PARTS, (part, name: string | undefined, key: string | undefined) => {
    if (key === undefined) {
      if (isItem(old) && !isItem(next)) isGone = true; // such as a home's mortgage
      [old, next] = [old, next].map((value) => (isItem(value) ? (value as Record<string, unknown>)[name ?? ""] : undefined));
      return part;
    }
    const position = Array.isArray(old) ? placeIn(old, key) : -1;
    if (position < 0) return part;
    const items = old as Items;
    const to = Array.isArray(next) ? movedTo(items, next, position) : -1;
    if (to < 0) isGone = true;
    const isId = withId(items, key) >= 0;
    [old, next] = [items[position], (next as Items | undefined)?.[to]];
    return isId ? part : `[${to}]`;
  });
  return isGone ? null : moved;
}

/** The path of what was also the spouse's of someone who is gone, and is only the spouse's now; null for anything else. */
function handedOn(before: Household, after: Household, path: string): string | null {
  const [, who, list, which, rest] = path.match(OF_A_PERSON) ?? [];
  const owner: Person | undefined = who === undefined ? undefined : before.people[placeIn(before.people, who)];
  const items = owner?.[list];
  if (!owner || !Array.isArray(items) || after.people.some(({ id }) => id === owner.id)) return null;
  const item = items[placeIn(items, which)];
  const alike = (other: unknown) => isItem(other) && contents(other) === contents(item);
  const shared = items.filter((other) => alike(other) && other.joint === true);
  for (const [position, heir] of after.people.entries()) {
    const theirs = heir[list];
    if (!Array.isArray(theirs)) continue;
    const found = sameIn(theirs, item);
    // The accounts that a person gets are the first ones they have.
    const to = found < 0 && shared.includes(item) ? theirs.flatMap((other, i) => (alike(other) ? [i] : []))[shared.indexOf(item)] : found;
    if (to === undefined || to < 0) continue;
    const inside = followed(item, theirs[to], rest);
    const owns = withId(before.people, who) >= 0 ? heir.id : position;
    return inside === null ? null : `people[${owns}].${list}[${withId(items, which) >= 0 ? which : to}]${inside}`;
  }
  return null;
}

/** `after`, an edit of `before`, with each warning accepted at one place still accepted there, and no other. */
export function followAccepted(before: Household, after: Household): Household {
  const accepted = after.meta.accepted_warnings;
  if (!Array.isArray(accepted) || accepted !== before.meta.accepted_warnings) return after;
  const kept = accepted.flatMap((entry: string) => {
    const at = entry.indexOf("@");
    if (at < 0) return [entry];
    const path = entry.slice(at + 1);
    const moved = handedOn(before, after, path) ?? followed(before, after, path);
    return moved === null ? [] : [`${entry.slice(0, at)}@${moved}`];
  });
  if (kept.length === accepted.length && kept.every((entry, i) => entry === accepted[i])) return after;
  const { accepted_warnings: _, ...meta } = after.meta;
  return { ...after, meta: kept.length > 0 ? { ...meta, accepted_warnings: kept } : meta };
}
