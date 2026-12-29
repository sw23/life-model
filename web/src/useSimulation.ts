import { useEffect, useRef, useState } from "react";
import type { Engine, Run, RunOutcome } from "./engine/types";
import type { Household } from "./household/types";

const DELAY_MS = 350;

export interface Simulation {
  /** The household that `outcome` or `error` is about. */
  household: Household | null;
  /** The newest outcome, which may be a list of errors. */
  outcome: RunOutcome | null;
  /** The newest run that has results. */
  completed: Run | null;
  error: string | null;
}

/** Simulate the household a moment after each edit. Edits made during a run are simulated once, at the latest. */
export function useSimulation(engine: Engine | null, household: Household): Simulation {
  const [last, setLast] = useState<{ household: Household; outcome: RunOutcome | null; error: string | null } | null>(null);
  const [completed, setCompleted] = useState<Run | null>(null);
  const next = useRef<Household | null>(null);
  const busyWith = useRef<Engine | null>(null);

  useEffect(() => {
    if (!engine) return;
    const timer = setTimeout(async () => {
      next.current = household;
      if (busyWith.current === engine) return; // the loop below picks it up
      busyWith.current = engine;
      while (next.current && busyWith.current === engine) {
        const current: Household = next.current;
        next.current = null;
        try {
          const outcome = await engine.run(current);
          setLast({ household: current, outcome, error: null });
          if (outcome.nominal) setCompleted({ household: current, outcome });
        } catch (error) {
          setLast({ household: current, outcome: null, error: (error as Error).message });
        }
      }
      if (busyWith.current === engine) busyWith.current = null;
    }, DELAY_MS);
    return () => clearTimeout(timer);
  }, [engine, household]);

  return {
    household: last?.household ?? null,
    outcome: last?.outcome ?? null,
    completed,
    error: last?.error ?? null,
  };
}
