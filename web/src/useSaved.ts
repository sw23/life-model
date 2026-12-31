import { type RefObject, useEffect, useRef, useState } from "react";
import type { Draft } from "./components/fields";
import { hasLeftWindow } from "./focus";
import { isChangedElsewhere, loadSaved, type Saved, save, watchSaved } from "./household/storage";
import type { Household } from "./household/types";

/** How long after the last digit a number counts as complete, though its field has not been left. */
const PAUSE_MS = 1000;

/**
 * Keep the household in the browser, unless another tab has saved another one since: then nothing is saved until `keep` is
 * called or that one is loaded. `follow` is asked first to load it, and says whether it has.
 *
 * A number that is being typed is "pending": it is saved once its field is left, on Enter, after a pause, or when the page is
 * hidden or left. Until then the browser has the household from before it.
 */
export function useSaved(household: Household, draft: RefObject<Draft | null>, follow: () => boolean) {
  const [saved, setSaved] = useState<Saved | "pending">("saved");
  const latest = useRef({ household, saved, follow });
  latest.current = { household, saved, follow };
  const pause = useRef<number | undefined>(undefined);
  /** The household from before the number being typed, once it is saved. */
  const start = useRef<Household | null>(null);

  const saveNow = () => {
    clearTimeout(pause.current);
    pause.current = undefined;
    setSaved(save(latest.current.household));
  };
  const saveLater = (meanwhile: Saved | "pending") => {
    setSaved(meanwhile);
    clearTimeout(pause.current);
    pause.current = window.setTimeout(saveNow, PAUSE_MS);
  };
  const keepUp = () => {
    const before = draft.current?.household ?? latest.current.household;
    if (before === latest.current.household) return saveNow();
    let result: Saved | "pending" = latest.current.saved;
    if (before !== start.current || result === "elsewhere") result = save(before);
    else if (isChangedElsewhere(before)) result = "elsewhere";
    if (result === "saved") start.current = before;
    saveLater(result === "saved" ? "pending" : result);
  };
  useEffect(keepUp, [household]);
  useEffect(() => {
    const savePending = () => {
      if (pause.current !== undefined) saveNow();
    };
    const onFocusOut = ({ target }: FocusEvent) => {
      if (!hasLeftWindow(target as Element)) savePending();
    };
    const onKeyDown = ({ key }: KeyboardEvent) => {
      if (key === "Enter") savePending();
    };
    const onHidden = () => {
      if (document.visibilityState === "hidden") savePending();
    };
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("keydown", onKeyDown);
    // A phone may end a page that is hidden without another word.
    document.addEventListener("visibilitychange", onHidden);
    window.addEventListener("pagehide", savePending);
    const stop = watchSaved(() => {
      const { household, saved, follow } = latest.current;
      if (!isChangedElsewhere(household)) {
        // The other tab has gone back to what this one knows. This one may be in the middle of a number.
        if (saved === "elsewhere") saveLater("pending");
      } else if (!follow()) setSaved("elsewhere");
    });
    return () => {
      stop();
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("visibilitychange", onHidden);
      window.removeEventListener("pagehide", savePending);
      clearTimeout(pause.current);
    };
  }, []);
  return {
    saved,
    /** Save this household over the one from the other tab, which is returned if there was one. */
    keep(): Household | null {
      const other = loadSaved();
      setSaved(save(household, true));
      return other;
    },
  };
}
