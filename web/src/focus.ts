/**
 * Whether a field that loses the focus keeps it for when the visitor comes back: they have gone to another window or tab,
 * perhaps to look up the number they are typing, and have not left the field.
 */
export const hasLeftWindow = (field: Element): boolean => !document.hasFocus() && document.activeElement === field;

/** Where the focus was last, other than in a message: the element, and everything it is in. */
let trail: HTMLElement[] = [];

/** Follow the focus, for `returnFocus`. The function returned stops that. */
export function watchFocus(): () => void {
  const onFocusIn = ({ target }: FocusEvent) => {
    const path: HTMLElement[] = [];
    for (let at = target as HTMLElement | null; at !== null; at = at.parentElement) path.push(at);
    if (!path.some(({ dataset }) => dataset.messages !== undefined)) trail = path;
  };
  document.addEventListener("focusin", onFocusIn);
  return () => document.removeEventListener("focusin", onFocusIn);
}

/** Focus what had the focus before a message did, or what that was in if it is gone, such as the button that removed an account. */
export function returnFocus(): void {
  for (const element of [...trail, document.querySelector("main")]) {
    if (!element?.isConnected || element === document.body) continue;
    if (element.tabIndex < 0) element.tabIndex = -1; // a part of the page, which cannot have the focus otherwise
    element.focus();
    if (document.activeElement === element) return;
  }
}
