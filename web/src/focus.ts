/**
 * Whether a field that loses the focus keeps it for when the visitor comes back: they have gone to another window or tab,
 * perhaps to look up the number they are typing, and have not left the field.
 */
export const hasLeftWindow = (field: Element): boolean => !document.hasFocus() && document.activeElement === field;
