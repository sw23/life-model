/// <reference lib="webworker" />
import { loadPyodide, version } from "pyodide";
import bridgeSource from "./bridge.py?raw";
import type { Request, Response } from "./messages";

const PACKAGES = ["pandas", "pydantic", "pyyaml", "jinja2", "tqdm"];

/**
 * Mesa imports SciPy for its spatial grids, which life-model does not use. This stands in for the two names it
 * imports, which saves a 14 MB download; calling either one is an error.
 */
const SCIPY_STAND_IN = `
import sys, types

def _unavailable(*args, **kwargs):
    raise NotImplementedError("SciPy is not part of the web app")

_scipy, _spatial, _distance = (types.ModuleType(n) for n in ("scipy", "scipy.spatial", "scipy.spatial.distance"))
_spatial.KDTree = type("KDTree", (), {"__init__": _unavailable})
_distance.cdist = _unavailable
_scipy.spatial, _spatial.distance = _spatial, _distance
sys.modules.update({m.__name__: m for m in (_scipy, _spatial, _distance)})
`;

const send = (message: Response) => self.postMessage(message);

async function fetchOk(url: string, options?: RequestInit): Promise<globalThis.Response> {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return response;
}

async function fetchWheels(): Promise<ArrayBuffer[]> {
  const base = `${import.meta.env.BASE_URL}wheels/`;
  // A new release replaces the wheels, so the list of them must be fresh.
  const names: string[] = await (await fetchOk(`${base}manifest.json`, { cache: "no-cache" })).json();
  return Promise.all(names.map(async (name) => (await fetchOk(base + name)).arrayBuffer()));
}

async function start(): Promise<(method: string, args: string) => string> {
  send({ type: "progress", message: "Downloading Python" });
  const wheels = fetchWheels();
  wheels.catch(() => {}); // reported where it is awaited
  const python = await loadPyodide({ indexURL: `https://cdn.jsdelivr.net/pyodide/v${version}/full/` });
  send({ type: "progress", message: "Downloading the simulator" });
  await python.loadPackage(PACKAGES, { messageCallback: () => {} });
  for (const wheel of await wheels) python.unpackArchive(wheel, "whl");
  send({ type: "progress", message: "Starting the simulator" });
  await python.runPythonAsync(SCIPY_STAND_IN);
  await python.runPythonAsync(bridgeSource);
  return python.globals.get("call");
}

const started = start();
started.then(
  () => send({ type: "ready" }),
  (error) => send({ type: "failed", message: error instanceof Error ? error.message : String(error) }),
);

self.onmessage = async ({ data }: MessageEvent<Request>) => {
  const call = await started.catch(() => null);
  if (call) send({ type: "reply", id: data.id, reply: call(data.method, data.arguments) });
};
