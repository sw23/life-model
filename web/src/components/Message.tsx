import { type ReactNode, type RefObject, useEffect, useLayoutEffect, useRef } from "react";
import { returnFocus, watchFocus } from "../focus";

interface Props {
  /** What it is about: another one is a new message. */
  about?: unknown;
  problem?: boolean;
  /** Whether it takes the focus when it appears. Otherwise the next Tab leads to it, unless the visitor goes elsewhere first. */
  takesFocus?: boolean;
  /** Holds the number that is being typed, if one is: the message waits for its end to take the focus. */
  typing?: RefObject<unknown>;
  onClose(): void;
  children: ReactNode;
}

/** Where the messages are, over the page. */
export function Messages({ children }: { children: ReactNode }) {
  useEffect(watchFocus, []);
  return (
    <div className="notices" data-messages="">
      {children}
    </div>
  );
}

/** Something to tell the visitor, with buttons for what to do about it. Escape closes it, and the focus goes back to where it was. */
export function Message({ about, problem, takesFocus, typing, onClose, children }: Props) {
  const section = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useLayoutEffect(() => {
    const message = section.current;
    if (!message) return;
    let isWaiting = takesFocus === true;
    let isNext = !isWaiting;
    const takeFocus = (isTyped = false) => {
      // Someone in another window has not left the field that they were in here.
      if (!isWaiting || !document.hasFocus() || (typing?.current && !isTyped)) return;
      isWaiting = false;
      if (!message.contains(document.activeElement)) message.focus();
    };
    takeFocus();
    /** Once the field has taken note of being left, and what is next has the focus. */
    const takeFocusSoon = () => setTimeout(takeFocus);
    const start = document.activeElement;
    const onFocusIn = ({ target }: FocusEvent) => {
      if (target !== start && !(target as Element).closest("[data-messages]")) isNext = false;
    };
    const onKeyDown = (event: KeyboardEvent) => {
      const { key, shiftKey, altKey, ctrlKey, metaKey, defaultPrevented } = event;
      if (defaultPrevented || altKey || ctrlKey || metaKey || document.querySelector("dialog[open]")) return;
      const focused = document.activeElement;
      const inMessage = focused?.closest("[data-messages]") != null;
      if (key === "Escape" && (!inMessage || message.contains(focused))) {
        event.preventDefault();
        close.current();
      } else if (key === "Tab" && !shiftKey && (isNext || isWaiting) && !inMessage) {
        event.preventDefault();
        message.querySelector("button")?.focus();
      } else if (key === "Enter" && !inMessage) setTimeout(() => takeFocus(true));
      if (message.contains(document.activeElement)) isNext = false;
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", takeFocusSoon);
    window.addEventListener("focus", takeFocusSoon);
    return () => {
      isWaiting = false;
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", takeFocusSoon);
      window.removeEventListener("focus", takeFocusSoon);
      if (message.contains(document.activeElement)) returnFocus();
    };
  }, [about]);
  return (
    <section ref={section} className={`card notice${problem ? " problem" : ""}`} role="alert" tabIndex={-1}>
      {children}
    </section>
  );
}
