/** A value and the ones it can go back and forward to. */
export interface History<T> {
  past: T[];
  present: T;
  future: T[];
  /** What the last step was part of, such as a visit to a field. Null when nothing more can join the step. */
  group: number | null;
}

const LIMIT = 100;

export const begin = <T>(present: T): History<T> => ({ past: [], present, future: [], group: null });

export const same = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other);

/** Go on to `next`. Changes of one group are one step, and none when they end where they began. */
export function change<T>(history: History<T>, next: T, group: number | null): History<T> {
  const { past, present } = history;
  if (group !== null && group === history.group) {
    const start = past[past.length - 1];
    return same(start, next) ? { ...begin(start), past: past.slice(0, -1) } : { ...history, present: next };
  }
  if (same(present, next)) return { ...history, present: next };
  return { past: [...past, present].slice(-LIMIT), present: next, future: [], group };
}

export function undo<T>({ past, present, future }: History<T>): History<T> {
  if (past.length === 0) return { past, present, future, group: null };
  return { past: past.slice(0, -1), present: past[past.length - 1], future: [present, ...future], group: null };
}

export function redo<T>({ past, present, future }: History<T>): History<T> {
  if (future.length === 0) return { past, present, future, group: null };
  return { past: [...past, present], present: future[0], future: future.slice(1), group: null };
}

/** The same present after a step from `value`, which `undo` then leads to. */
export const comeFrom = <T>({ past, present, future }: History<T>, value: T): History<T> => ({
  past: [...past, value].slice(-LIMIT),
  present,
  future,
  group: null,
});

/** `next` in the place of the present, as one that the steps before and after lead to and from as well. */
export const replacePresent = <T>({ past, future }: History<T>, next: T): History<T> => ({ past, present: next, future, group: null });
