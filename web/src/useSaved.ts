import { type RefObject, useEffect, useRef, useState } from "react";
import type { Draft } from "./components/fields";
import { hasLeftWindow } from "./focus";
import { isChangedElsewhere, type Saved, save, watchSaved } from "./household/storage";
import type { Household } from "./household/types";

/** How long after the last digit a number counts as complete, though its field has not been left. */
const PAUSE_MS = 1000;

/**
 * Keep the household in the browser, unless another tab has saved another one since: then nothing is saved until `keep` is
 * called or that one is loaded. While a number is being typed, the household from before it is kept, so that closing the page
 * does not leave half a number.
 */
export function useSaved(household: Household, draft: RefObject<Draft | null>): { saved: Saved; keep(): void } {
  const [saved, setSaved] = useState<Saved>("saved");
  const latest = useRef(household);
  latest.current = household;
  const pause = useRef<number | undefined>(undefined);

  const saveNow = () => {
    clearTimeout(pause.current);
    pause.current = undefined;
    setSaved(save(latest.current));
  };
  useEffect(() => {
    if (draft.current === null) return saveNow();
    setSaved(save(draft.current.household));
    clearTimeout(pause.current);
    pause.current = window.setTimeout(saveNow, PAUSE_MS);
  }, [household]);
  useEffect(() => {
    const onFocusOut = ({ target }: FocusEvent) => {
      if (pause.current !== undefined && !hasLeftWindow(target as Element)) saveNow();
    };
    document.addEventListener("focusout", onFocusOut);
    const stop = watchSaved(() =>
      setSaved((last) => (isChangedElsewhere(latest.current) ? "elsewhere" : last === "elsewhere" ? save(latest.current) : last)),
    );
    return () => {
      stop();
      document.removeEventListener("focusout", onFocusOut);
      clearTimeout(pause.current);
    };
  }, []);
  return { saved, keep: () => setSaved(save(latest.current, true)) };
}
