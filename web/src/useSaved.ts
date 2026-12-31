import { type RefObject, useEffect, useRef, useState } from "react";
import type { Draft } from "./components/fields";
import { hasLeftWindow } from "./focus";
import { isChangedElsewhere, isSaved, loadSaved, type Saved, save, startAnew, watchSaved } from "./household/storage";
import type { Household } from "./household/types";
import { alone, hasLeadingChange, type Unfinished, withoutHalf } from "./household/unfinished";

/** How long after the last digit a number counts as complete, though its field has not been left. */
const PAUSE_MS = 1000;

/**
 * Keep the household in the browser, unless another tab has saved another one since: then nothing is saved until `keep` is
 * called or that one is loaded. `follow` is asked first to load it, and says whether it has.
 *
 * A number that is being typed is "pending": it is saved once its field is left, on Enter, after a pause, or when the page is
 * hidden or left. Until then the browser has the household from before it. When the page may end in the middle of a number, what
 * there is of it is saved without what depends on it, and `unfinished` is what the last visit left so.
 */
export function useSaved(household: Household, draft: RefObject<Draft | null>, unfinished: RefObject<Unfinished | null>, follow: () => boolean) {
  const [saved, setSaved] = useState<Saved | "pending">("saved");
  const latest = useRef({ household, saved, follow });
  latest.current = { household, saved, follow };
  const pause = useRef<number | undefined>(undefined);
  const isPending = useRef(false);
  /** The household from before the number being typed, once it is saved. */
  const start = useRef<Household | null>(null);
  /** What tells edits of one household from another household that took its place: the edits have the same. */
  const kin = useRef(new WeakMap<Household, object>());
  const last = useRef(household);

  const saveAsIs = (next: Household) => {
    const left = unfinished.current;
    return save(next, false, left && withoutHalf(left, next) ? left : undefined);
  };
  /** Save the household, in which a number is still being typed unless its field was left. */
  const saveNow = (when: "left" | "typing" | "ending") => {
    clearTimeout(pause.current);
    isPending.current = false;
    const { household } = latest.current;
    const typedFrom = when === "left" ? undefined : draft.current?.household;
    if (typedFrom === undefined || !hasLeadingChange(typedFrom, household)) return setSaved(saveAsIs(household));
    const before = (unfinished.current && withoutHalf(unfinished.current, typedFrom)) ?? typedFrom;
    const half = when === "ending" ? alone(before, household) : household;
    const result = save(half, false, { before, half });
    isPending.current = half !== household; // for a page that goes on after all
    setSaved(result === "saved" && isPending.current ? "pending" : result);
  };
  const saveLater = (meanwhile: Saved | "pending") => {
    setSaved(meanwhile);
    clearTimeout(pause.current);
    isPending.current = true;
    pause.current = window.setTimeout(() => saveNow("typing"), PAUSE_MS);
  };
  const keepUp = () => {
    const was = last.current;
    last.current = household;
    if (!kin.current.has(household)) kin.current.set(household, kin.current.get(was) ?? {});
    if (kin.current.get(household) !== kin.current.get(was) && !isSaved(household)) startAnew();

    const before = draft.current?.household ?? household;
    if (before === household) return saveNow("left");
    let result: Saved | "pending" = latest.current.saved;
    if (before !== start.current || result === "elsewhere") result = saveAsIs(before);
    else if (isChangedElsewhere(before)) result = "elsewhere";
    if (result === "saved") start.current = before;
    saveLater(result === "saved" ? "pending" : result);
  };
  useEffect(keepUp, [household]);
  useEffect(() => {
    const savePending = (when: Parameters<typeof saveNow>[0]) => {
      if (isPending.current) saveNow(when);
    };
    const onFocusOut = ({ target }: FocusEvent) => {
      if (!hasLeftWindow(target as Element)) savePending("left");
    };
    const onKeyDown = ({ key }: KeyboardEvent) => {
      if (key === "Enter") savePending("typing");
    };
    // A phone may end a page that is hidden without another word.
    const onVisibility = () => {
      if (document.visibilityState === "hidden") savePending("ending");
      else if (isPending.current) saveLater(latest.current.saved);
    };
    const onPageHide = () => savePending("ending");
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onPageHide);
    const check = () => {
      const { household, saved, follow } = latest.current;
      if (!isChangedElsewhere(household)) {
        // The other tab has gone back to what this one knows. This one may be in the middle of a number.
        if (saved === "elsewhere") saveLater("pending");
      } else if (!follow()) setSaved("elsewhere");
    };
    const stop = watchSaved(check);
    // Another tab may have saved one after this page read what was stored and before it listened.
    queueMicrotask(check); // `follow` renders, which an effect cannot
    return () => {
      stop();
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", onPageHide);
      clearTimeout(pause.current);
    };
  }, []);
  return {
    saved,
    /** Say that a household that takes the place of the one on the page is another, and not that one with a change. */
    isAnother: (next: Household) => kin.current.set(next, {}),
    /** Save this household over the one from the other tab, which is returned if there was one. */
    keep(): { result: Saved; other: Household | null } {
      const other = loadSaved();
      const left = unfinished.current;
      const result = save(household, true, left && withoutHalf(left, household) ? left : undefined);
      setSaved(result);
      return { result, other };
    },
  };
}
