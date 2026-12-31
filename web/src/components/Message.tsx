import { type ReactNode, useEffect, useLayoutEffect, useRef } from "react";
import { returnFocus, watchFocus } from "../focus";

interface Props {
  /** What it is about: another one is a new message. */
  about?: unknown;
  problem?: boolean;
  /** Whether it takes the focus when it appears, also from someone who is typing. Otherwise the next Tab leads to it. */
  takesFocus?: boolean;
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
export function Message({ about, problem, takesFocus, onClose, children }: Props) {
  const section = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useLayoutEffect(() => {
    const message = section.current;
    if (!message) return;
    const takeFocus = () => message.focus();
    if (takesFocus) {
      // Someone in another window has not left the field that they were in here, perhaps in the middle of a number.
      if (document.hasFocus()) takeFocus();
      else window.addEventListener("focus", takeFocus, { once: true });
    }
    let isNext = !takesFocus;
    const onKeyDown = (event: KeyboardEvent) => {
      const { key, shiftKey, altKey, ctrlKey, metaKey, defaultPrevented } = event;
      if (defaultPrevented || altKey || ctrlKey || metaKey || document.querySelector("dialog[open]")) return;
      const focused = document.activeElement;
      const inMessage = focused?.closest("[data-messages]") != null;
      if (key === "Escape" && (!inMessage || message.contains(focused))) {
        event.preventDefault();
        close.current();
      } else if (key === "Tab" && !shiftKey && isNext && !inMessage) {
        event.preventDefault();
        message.querySelector("button")?.focus();
      }
      if (message.contains(document.activeElement)) isNext = false;
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("focus", takeFocus);
      if (message.contains(document.activeElement)) returnFocus();
    };
  }, [about]);
  return (
    <section ref={section} className={`card notice${problem ? " problem" : ""}`} role="alert" tabIndex={-1}>
      {children}
    </section>
  );
}
