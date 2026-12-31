import { expect, it } from "vitest";
import { begin, change, comeFrom, type History, redo, replacePresent, undo } from "./history";

const after = (...changes: [string, (number | null)?][]) =>
  changes.reduce<History<string>>((history, [next, group = null]) => change(history, next, group), begin("a"));

it("goes back and forward a step at a time, and no further than there are steps", () => {
  const history = after(["b"], ["c"]);
  expect(undo(history).present).toBe("b");
  expect(undo(undo(undo(history))).present).toBe("a");
  expect(redo(undo(undo(history))).present).toBe("b");
  expect(redo(redo(redo(undo(undo(history))))).present).toBe("c");
});

it("forgets what was undone once something else is changed", () => {
  const history = change(undo(after(["b"], ["c"])), "d", null);
  expect(redo(history).present).toBe("d");
  expect(undo(history).present).toBe("b");
});

it("takes the typing of one visit to a field as one step", () => {
  const history = after(["7", 1], ["70", 1], ["700", 1], ["700, 8", 2]);
  expect(undo(history).present).toBe("700");
  expect(undo(undo(history)).present).toBe("a");
});

it("has no step for typing that ends where it began", () => {
  const history = after(["b"], ["bc", 1], ["b", 1]);
  expect(undo(history).present).toBe("a");
  expect(undo(change(history, "bd", 1)).present).toBe("b"); // the same visit goes on
});

it("does not add to a step that was undone and done again", () => {
  const history = change(redo(undo(after(["b", 1]))), "c", 1);
  expect(undo(history).present).toBe("b");
});

it("has no step for a change to the same value, and keeps what can be redone", () => {
  const history = change(undo(after(["b"])), "a", null);
  expect(history.past).toEqual([]);
  expect(redo(history).present).toBe("b");
});

it("keeps the last hundred steps", () => {
  const history = after(...Array.from({ length: 150 }, (_, i): [string] => [String(i)]));
  expect(history.past).toHaveLength(100);
  expect(history.past.at(-1)).toBe("148");
});

it("puts another value in the place of the present, which leaves the steps around it", () => {
  const twice = change(change(begin("a"), "b", 1), "c", null);
  const between = undo(twice);
  expect(replacePresent(between, "x")).toEqual({ past: ["a"], present: "x", future: ["c"], group: null });
  expect(change(replacePresent({ ...twice, group: 7 }, "x"), "y", 7).past).toEqual(["a", "b", "x"]);
});

it("can come from a value that was elsewhere, which is one more step back", () => {
  const history = comeFrom(undo(after(["b"], ["c"])), "x");
  expect(history).toEqual({ past: ["a", "x"], present: "b", future: ["c"], group: null });
  expect(redo(undo(history))).toEqual(history);
  expect(comeFrom(after(...Array.from({ length: 150 }, (_, i): [string] => [String(i)])), "x").past).toHaveLength(100);
});
