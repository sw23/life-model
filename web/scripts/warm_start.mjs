// Prepares, in web/public/wheels, what lets the app start sooner. Run it after build_wheels.py; without it the app
// works, but starts more slowly.
//
// - bytecode-*.zip: the Python modules the app imports, compiled by the same Pyodide that the browser runs.
// - start.json: what the form offers, and the results of an unedited new household, to show while Python starts.
import { createHash } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { startPython } from "../src/engine/python.ts";
import { COUNTRY_CODES, DEFAULT_COUNTRY } from "../src/household/countries/index.ts";
import { newHousehold } from "../src/household/edit.ts";

const WEB = new URL("..", import.meta.url).pathname;
const WHEELS = `${WEB}public/wheels/`;
const CACHE = `${WEB}node_modules/.cache/pyodide`;

const COMPILE = `
import io, os, py_compile, sys, zipfile
from importlib.util import cache_from_source

# Unchecked: Python must not compare it with the source, whose date differs in a browser.
UNCHECKED = py_compile.PycInvalidationMode.UNCHECKED_HASH

compiled = io.BytesIO()
with zipfile.ZipFile(compiled, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for module in list(sys.modules.values()):
        source = getattr(module, "__file__", None)
        if source and source.endswith(".py") and os.path.exists(source):
            py_compile.compile(source, "/tmp/module.pyc", doraise=True, invalidation_mode=UNCHECKED)
            archive.write("/tmp/module.pyc", cache_from_source(source).lstrip("/"))
compiled.getvalue()
`;
const NOT_COMPILED = `
import os, sys
[m.__name__ for m in list(sys.modules.values())
 if (getattr(m, "__file__", None) or "").endswith(".py") and os.path.exists(m.__file__) and not os.path.exists(m.__cached__)]
`;

const manifest = JSON.parse(readFileSync(`${WHEELS}manifest.json`, "utf8"));
const wheels = manifest.wheels.map((name) => new Uint8Array(readFileSync(WHEELS + name)).buffer);
const bridge = readFileSync(`${WEB}src/engine/bridge.py`, "utf8");
mkdirSync(CACHE, { recursive: true });
const start = (bytecode) =>
  startPython({ packageCacheDir: CACHE, stdout: () => {} }, Promise.resolve({ wheels, bytecode }), bridge);
const ask = (call, method, ...args) => {
  const reply = JSON.parse(call(method, JSON.stringify(args)));
  if ("error" in reply) throw new Error(reply.error);
  return reply.value;
};

const first = await start(null);
const catalog = ask(first.call, "catalog");
// A site published in December is still there in January.
const year = new Date().getFullYear();
const runs = [year, year + 1].map((startYear) => {
  const household = newHousehold(startYear);
  const outcome = ask(first.call, "run", household);
  if (outcome.findings.length > 0) throw new Error(`A new household has findings: ${JSON.stringify(outcome.findings)}`);
  return { household, outcome };
});
ask(first.call, "explain", year + 1); // and what it imports
for (const country of COUNTRY_CODES.filter((code) => code !== DEFAULT_COUNTRY)) {
  const run = ask(first.call, "run", newHousehold(year, country)); // imports the country's rules
  // Someone who lives on savings can have a low income, for which a country may pay what the simulator does not.
  const findings = run.findings.filter(({ code }) => code !== "supplement_not_paid");
  if (findings.length > 0) throw new Error(`A new household in ${country} has findings: ${JSON.stringify(findings)}`);
}
const bytecode = first.python.runPython(COMPILE).toJs();

const second = await start(bytecode.slice().buffer);
const missed = second.python.runPython(NOT_COMPILED).toJs();
if (missed.length > 0) throw new Error(`The browser would still compile ${missed.join(", ")}`);
if (JSON.stringify(ask(second.call, "run", runs[0].household)) !== JSON.stringify(runs[0].outcome))
  throw new Error("The compiled simulator gives other results");

const name = `bytecode-${createHash("sha256").update(bytecode).digest("hex").slice(0, 12)}.zip`;
for (const old of readdirSync(WHEELS)) if (old.startsWith("bytecode-")) rmSync(WHEELS + old);
writeFileSync(WHEELS + name, bytecode);
writeFileSync(`${WHEELS}start.json`, JSON.stringify({ catalog, runs }));
writeFileSync(`${WHEELS}manifest.json`, `${JSON.stringify({ ...manifest, bytecode: name }, null, 2)}\n`);
console.log(`${name}: ${(bytecode.length / 1e6).toFixed(1)} MB`);
process.exit(0); // Pyodide keeps Node running
