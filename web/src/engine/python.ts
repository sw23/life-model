import { loadPyodide, type PyodideAPI, type PyodideConfig } from "pyodide";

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

/** What the page's own server has for Python. */
export interface Archives {
  wheels: ArrayBuffer[];
  /** What `scripts/warm_start.mjs` compiled, or null to compile everything here, which takes seconds. */
  bytecode: ArrayBuffer | null;
}

export type Call = (method: string, args: string) => string;

/** Python with the simulator loaded, and `bridge.py`'s way in. */
export async function startPython(
  config: PyodideConfig,
  archives: Promise<Archives>,
  bridgeSource: string,
  onProgress: (message: string) => void = () => {},
): Promise<{ python: PyodideAPI; call: Call }> {
  archives.catch(() => {}); // reported where it is awaited
  onProgress("Downloading Python");
  const python = await loadPyodide(config);
  onProgress("Downloading the simulator");
  await python.loadPackage(PACKAGES, { messageCallback: () => {} });
  const { wheels, bytecode } = await archives;
  for (const wheel of wheels) python.unpackArchive(wheel, "whl");
  // Python ignores bytecode from another version of itself, and compiles the source instead.
  if (bytecode) python.unpackArchive(bytecode, "zip", { extractDir: "/" });
  onProgress("Starting the simulator");
  await python.runPythonAsync(SCIPY_STAND_IN);
  await python.runPythonAsync(bridgeSource);
  return { python, call: python.globals.get("call") };
}
