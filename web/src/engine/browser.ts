import type { Request, Response } from "./messages";
import type { Engine } from "./types";

export type EngineStatus =
  | { state: "loading"; message: string }
  | { state: "ready" }
  /** `wasReady` when it stopped after it had started. */
  | { state: "failed"; message: string; wasReady: boolean };

interface Waiting {
  resolve(value: unknown): void;
  reject(error: Error): void;
}

/** life-model running in a Web Worker in this browser. Calls made before it is ready wait for it. */
export function startBrowserEngine(onStatus: (status: EngineStatus) => void): Engine {
  const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  const waiting = new Map<number, Waiting>();
  let nextId = 0;
  let failure: string | null = null;
  let wasReady = false;

  const fail = (message: string) => {
    failure = message;
    for (const { reject } of waiting.values()) reject(new Error(message));
    waiting.clear();
    onStatus({ state: "failed", message, wasReady });
  };

  worker.onerror = (event) => fail(event.message || "The simulator could not start.");
  worker.onmessage = ({ data }: MessageEvent<Response>) => {
    if (data.type === "progress") onStatus({ state: "loading", message: data.message });
    else if (data.type === "ready") {
      wasReady = true;
      onStatus({ state: "ready" });
    }
    else if (data.type === "failed") fail(data.message);
    else {
      const call = waiting.get(data.id);
      waiting.delete(data.id);
      const reply = JSON.parse(data.reply) as { value: unknown } | { error: string };
      if ("error" in reply) call?.reject(new Error(reply.error));
      else call?.resolve(reply.value);
    }
  };

  const call = <T>(method: string, ...args: unknown[]): Promise<T> =>
    new Promise<T>((resolve, reject) => {
      if (failure !== null) return reject(new Error(failure));
      const id = nextId++;
      waiting.set(id, { resolve: resolve as (value: unknown) => void, reject });
      worker.postMessage({ id, method, arguments: JSON.stringify(args) } satisfies Request);
    });

  return {
    catalog: () => call("catalog"),
    example: (name) => call("example", name),
    parse: (text) => call("parse", text),
    upgrade: (household) => call("upgrade", household),
    toYaml: (household) => call("toYaml", household),
    run: (household) => call("run", household),
    runAside: (household) => call("run", household, false),
    explain: (year) => call("explain", year),
    validate: (household) => call("validate", household),
    change: (household, patch) => call("change", household, patch),
    householdFormat: (section) => call("householdFormat", section ?? null),
    dispose: () => worker.terminate(),
  };
}
