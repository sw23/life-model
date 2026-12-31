import { type RefObject, useEffect, useRef } from "react";
import { type AgentTool, agentTools } from "./agentTools";
import type { Draft } from "./components/fields";
import type { Engine, RunOutcome } from "./engine/types";
import type { UsualRates } from "./household/edit";
import type { Household } from "./household/types";
import type { Simulation } from "./useSimulation";

/** WebMCP, which Chrome offers behind a flag or an origin trial; other browsers do not have it. */
interface ModelContext {
  registerTool(tool: AgentTool, options: { signal: AbortSignal }): Promise<void> | void;
}

const modelContext = () => (document as Document & { modelContext?: ModelContext }).modelContext;

export const supportsAgents = () => modelContext() !== undefined;

interface Page {
  engine: Engine | null;
  /** Why the simulator could not start. */
  failure: string | null;
  household: Household;
  /** Null until the household is known to be in today's format. */
  simulation: Simulation | null;
  rates: UsualRates;
  draft: RefObject<Draft | null>;
  /** `isAnother` tells a household that takes the place of the one on the page from that one with a change. */
  onReplace(household: Household, isAnother: boolean): void;
}

/** Offer the page to AI agents in the browser as WebMCP tools. */
export function useAgentTools(page: Page) {
  const latest = useRef(page);
  latest.current = page;
  const waiting = useRef(new Set<() => void>());
  useEffect(() => {
    for (const check of waiting.current) check();
  });

  useEffect(() => {
    const context = modelContext();
    if (!context) return;
    const outcome = () =>
      new Promise<RunOutcome>((resolve, reject) => {
        const check = () => {
          const { failure, household, simulation } = latest.current;
          const done = simulation?.household === household;
          if (failure === null && !done) return;
          waiting.current.delete(check);
          if (failure === null && simulation?.outcome) resolve(simulation.outcome);
          else reject(new Error(failure ?? simulation?.error ?? "The simulation stopped."));
        };
        waiting.current.add(check);
        check();
      });
    const tools = agentTools({
      engine: () => {
        const { engine } = latest.current;
        if (!engine) throw new Error("The simulator has not started yet.");
        return engine;
      },
      household: () => latest.current.household,
      rates: () => latest.current.rates,
      // Someone who has gone to another window, perhaps to the agent's, is not typing.
      isTyping: () => latest.current.draft.current !== null && document.hasFocus(),
      replace: (household, isAnother) => {
        latest.current.draft.current?.finish();
        latest.current.onReplace(household, isAnother);
        latest.current = { ...latest.current, household }; // so that outcome() waits for this one
      },
      outcome,
    });
    const registered = new AbortController();
    const { signal } = registered;
    // All of the tools or none, so that an agent does not find half of them.
    Promise.all(tools.map(async (tool) => context.registerTool(tool, { signal }))).catch((error) => {
      if (signal.aborted) return;
      registered.abort();
      console.warn("The page's tools for AI agents are not available:", error);
    });
    return () => registered.abort();
  }, []);
}
