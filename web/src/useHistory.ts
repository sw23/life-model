import { useEffect, useRef, useState } from "react";
import { hasLeftWindow } from "./focus";
import { begin, change, comeFrom, redo, replacePresent, undo } from "./history";

/** The text field that has the focus, if one has. */
function focusedText(): HTMLInputElement | null {
  const element = document.activeElement;
  return element instanceof HTMLInputElement && element.type === "text" ? element : null;
}

/** Which of the two a key press asks for. Shift and Z is redo everywhere; Windows has Ctrl+Y as well. */
function requested({ key, ctrlKey, metaKey, shiftKey, altKey }: KeyboardEvent): "undo" | "redo" | null {
  if (altKey || !(ctrlKey || metaKey)) return null;
  const letter = key.toLowerCase();
  if (letter === "z") return shiftKey ? "redo" : "undo";
  return letter === "y" && ctrlKey && !shiftKey ? "redo" : null;
}

/** State that can be undone and redone, also with the keyboard. */
export function useHistory<T>(initial: () => T) {
  const [history, setHistory] = useState(() => begin(initial()));
  /** The latest visit to a field, and its text at the start. `field` is null once the visit is over. */
  const visit = useRef<{ id: number; text: string; field: EventTarget | null }>({ id: 0, text: "", field: null });
  const canUndo = history.past.length > 0;
  const canRedo = history.future.length > 0;

  useEffect(() => {
    const onFocusIn = ({ target }: FocusEvent) => {
      if (target === visit.current.field) return; // back from another window
      visit.current = { id: visit.current.id + 1, text: focusedText()?.value ?? "", field: target };
    };
    const onFocusOut = ({ target }: FocusEvent) => {
      if (!hasLeftWindow(target as Element)) visit.current.field = null;
    };
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    return () => {
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
    };
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const wanted = requested(event);
      if (wanted === null || document.querySelector("dialog[open]")) return;
      const field = focusedText();
      // The browser undoes what was typed since the field was entered, a word at a time.
      if (field && field.value !== visit.current.text) return;
      if (!(wanted === "undo" ? canUndo : canRedo)) return;
      event.preventDefault();
      field?.blur(); // a field in use shows its own text, not what this changes it to
      setHistory(wanted === "undo" ? undo : redo);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [canUndo, canRedo]);

  return {
    value: history.present,
    canUndo,
    canRedo,
    /** One step. */
    set: (next: T) => setHistory((last) => change(last, next, null)),
    /** One step for each visit to a text field, however much is typed. */
    type: (next: T) => {
      const group = focusedText() ? visit.current.id : null;
      setHistory((last) => change(last, next, group));
    },
    /** Start again from `next`, with nothing to undo. */
    reset: (next: T) => setHistory(begin(next)),
    /** Take `next` in the place of the value, which is no step. */
    replace: (next: T) => setHistory((last) => replacePresent(last, next)),
    /** Have the next undo lead to `value`. */
    comeFrom: (value: T) => setHistory((last) => comeFrom(last, value)),
    undo: () => setHistory(undo),
    redo: () => setHistory(redo),
  };
}
