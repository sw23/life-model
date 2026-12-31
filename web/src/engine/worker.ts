/// <reference lib="webworker" />
import { version } from "pyodide";
import bridgeSource from "./bridge.py?raw";
import type { Request, Response } from "./messages";
import { type Archives, startPython } from "./python";

const send = (message: Response) => self.postMessage(message);

async function fetchOk(url: string, options?: RequestInit): Promise<globalThis.Response> {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return response;
}

async function fetchArchives(): Promise<Archives> {
  const base = `${import.meta.env.BASE_URL}wheels/`;
  const download = async (name: string) => (await fetchOk(base + name)).arrayBuffer();
  // A new release replaces the files, so the list of them must be fresh.
  const list: { wheels: string[]; bytecode?: string } = await (
    await fetchOk(`${base}manifest.json`, { cache: "no-cache" })
  ).json();
  const [bytecode, ...wheels] = await Promise.all([
    list.bytecode ? download(list.bytecode).catch(() => null) : null, // only makes the start faster
    ...list.wheels.map(download),
  ]);
  return { wheels: wheels as ArrayBuffer[], bytecode };
}

// The exact version in package.json, whose files the CDN never changes.
const started = startPython(
  { indexURL: `https://cdn.jsdelivr.net/pyodide/v${version}/full/` },
  fetchArchives(),
  bridgeSource,
  (message) => send({ type: "progress", message }),
);
const fail = (error: unknown) => send({ type: "failed", message: error instanceof Error ? error.message : String(error) });
started.then(() => send({ type: "ready" }), fail);

self.onmessage = async ({ data }: MessageEvent<Request>) => {
  const python = await started.catch(() => null);
  if (!python) return;
  try {
    send({ type: "reply", id: data.id, reply: python.call(data.method, data.arguments) });
  } catch (error) {
    fail(error); // `call` returns what goes wrong in the simulator, so this is Python itself, which has to start again
  }
};
