import type { Household } from "./types";

/**
 * A household can accept a warning of the simulator at one place: `meta.accepted_warnings` has `code@path` for it, with the
 * positions of items in their lists. An edit that removes or adds items moves the ones after them, whose warnings must not
 * change places.
 */

type Items = unknown[];
const isItem = (value: unknown): value is { id?: unknown } => typeof value === "object" && value !== null;

/** Where the item at `position` is after an edit, which may have changed it; null when it is gone, or cannot be told. */
function movedTo(before: Items, after: Items, position: number): number | null {
  const item = before[position];
  const id = isItem(item) ? item.id : undefined;
  const found = after.findIndex((other) => other === item || (id !== undefined && isItem(other) && other.id === id));
  if (found >= 0) return found;
  return id === undefined && after.length === before.length ? position : null;
}

/** The path after an edit; null when what it led to is gone. The simulator also takes ids for positions, which stay. */
function movedPath(before: Household, after: Household, path: string): string | null {
  let [old, next]: unknown[] = [before, after];
  let isGone = false;
  const moved = path.replace(/(\w+)|\[(\d+)\]/g, (part, name: string | undefined, position: string | undefined) => {
    if (name !== undefined) {
      [old, next] = [old, next].map((value) => (isItem(value) ? (value as Record<string, unknown>)[name] : undefined));
      return part;
    }
    if (!Array.isArray(old) || Number(position) >= old.length) return part;
    const to = Array.isArray(next) ? movedTo(old, next, Number(position)) : null;
    if (to === null) isGone = true;
    [old, next] = [old[Number(position)], to === null ? undefined : (next as Items)[to]];
    return `[${to ?? position}]`;
  });
  return isGone ? null : moved;
}

/** `after`, an edit of `before`, with each warning accepted at one place still accepted there, and no other. */
export function followAccepted(before: Household, after: Household): Household {
  const accepted = after.meta.accepted_warnings;
  if (!Array.isArray(accepted) || accepted !== before.meta.accepted_warnings) return after;
  const kept = accepted.flatMap((entry: string) => {
    const [code, path] = entry.split("@", 2);
    if (path === undefined) return [entry];
    const moved = movedPath(before, after, path);
    return moved === null ? [] : [`${code}@${moved}`];
  });
  if (kept.length === accepted.length && kept.every((entry, i) => entry === accepted[i])) return after;
  const { accepted_warnings: _, ...meta } = after.meta;
  return { ...after, meta: kept.length > 0 ? { ...meta, accepted_warnings: kept } : meta };
}
