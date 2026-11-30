# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Every module and every legacy import path imports on its own, in a fresh interpreter.

The modules are split into batches, one subprocess each. For each module the subprocess forgets every ``life_model``
module it has loaded and imports that one module afresh, so each import starts from an interpreter in which nothing
of ``life_model`` has run (as a user's first ``import`` does) and no test has registered anything.

While importing, the subprocess records the import graph: each import statement a ``life_model`` module runs at
import time, and the edges into a module that is still initializing (an import cycle: the importer sees the target
half built). Those cycle edges are compared with :data:`KNOWN_CYCLES`, so a change that adds a cycle fails here,
naming the edge, before it fails somewhere else as a half-initialized import. A cycle that disappears must be removed
from the list too.
"""

import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]

#: Import paths kept for callers that are not module files of their own: ``module:name`` imports ``name`` from
#: ``module``.
LEGACY_PATHS = (
    "life_model:FilingStatus",
    "life_model.healthcare:Medicare",
    "life_model.dependents:Plan529",
    "life_model.policies:RothConversionPolicy",
    "life_model.policies:convert_to_roth",
    "life_model.policies:bracket_top",
    "life_model.policies:conversion_room",
    "life_model.config.models:USConfigModel",
    "life_model.config.models:UnknownStateError",
    "life_model.config.models:US_STATE_CODES",
    "life_model.base_classes:TaxTreatment",
    "life_model.base_classes:TaxAdvantagedAccount",
    "life_model.base_classes:RetirementAccount",
    "life_model.people.tax_unit:TaxUnit",
    "life_model.countries:DEFAULT_COUNTRY",
    "life_model.countries:_SIMULATED",
    "life_model.countries.us:US",
    "life_model.countries.ca:CA",
)

#: Import-time edges into a module that is still initializing: ``(importer, imported)``.
KNOWN_CYCLES = frozenset(
    {
        ("life_model.config.models", "life_model.countries.us"),
        ("life_model.countries.ca", "life_model.countries"),
        ("life_model.countries.ca.features", "life_model.countries"),
        ("life_model.countries.ca.provinces", "life_model.countries"),
        ("life_model.countries.ca.spec_models", "life_model.spec"),
        ("life_model.countries.ca.spec_models", "life_model.spec.schema"),
        ("life_model.countries.us", "life_model.countries"),
        ("life_model.countries.us.income_rules", "life_model.tax.income"),
        ("life_model.countries.us.reconcile", "life_model.spec"),
        ("life_model.countries.us.reconcile", "life_model.spec.schema"),
        ("life_model.countries.us.reconcile.actuals", "life_model.spec.schema"),
        ("life_model.countries.us.regions", "life_model.tax.income"),
        ("life_model.countries.us.spec", "life_model.spec"),
        ("life_model.countries.us.spec", "life_model.spec.schema"),
        ("life_model.countries.us.tax.return_record", "life_model.tax.income"),
        ("life_model.countries.us.tax.state", "life_model.tax.income"),
        ("life_model.countries.us.tax_system", "life_model.countries.us"),
        ("life_model.countries.us.tax_system", "life_model.tax.income"),
        ("life_model.spec.builder", "life_model.spec"),
        ("life_model.spec.core_fragment", "life_model.spec"),
        ("life_model.spec.core_fragment", "life_model.spec.schema"),
        ("life_model.spec.events", "life_model.spec"),
        ("life_model.spec.extract", "life_model.spec"),
        ("life_model.spec.residence", "life_model.spec"),
        ("life_model.spec.schema", "life_model.spec"),
        ("life_model.spec.validate", "life_model.spec"),
    }
)

#: The subprocess: imports each item of ``argv[1]`` (a JSON list) afresh and prints the errors, the import edges and
#: the edges into an initializing module, as JSON.
_PROBE = r"""
import builtins, importlib, importlib.util, json, sys, traceback

real_import = builtins.__import__
edges, cycles = set(), set()


def ours(name):
    return name == "life_model" or name.startswith("life_model.")


def initializing(name):
    module = sys.modules.get(name)
    return module is not None and bool(getattr(getattr(module, "__spec__", None), "_initializing", False))


def recording_import(name, globals=None, locals=None, fromlist=(), level=0):
    importer = (globals or {}).get("__name__") or ""
    targets = []
    if ours(importer):
        base = name
        if level:
            package = globals.get("__package__") or importer.rpartition(".")[0]
            base = importlib.util.resolve_name("." * level + name, package)
        if ours(base):
            targets = [base] + [f"{base}.{item}" for item in fromlist or () if item != "*"]
    half_built = {target for target in targets if target != importer and initializing(target)}
    result = real_import(name, globals, locals, fromlist, level)
    for target in targets:
        if target in sys.modules and target != importer:
            edges.add((importer, target))
            if target in half_built:
                cycles.add((importer, target))
    return result


builtins.__import__ = recording_import
errors = {}
for item in json.loads(sys.argv[1]):
    for name in [m for m in sys.modules if ours(m)]:
        del sys.modules[name]
    module, _, attribute = item.partition(":")
    try:
        loaded = importlib.import_module(module)
        if attribute:
            getattr(loaded, attribute)
    except BaseException:
        errors[item] = traceback.format_exc(limit=-8)
print(json.dumps({"errors": errors, "edges": sorted(edges), "cycles": sorted(cycles)}))
"""

#: How many subprocesses import the modules, side by side.
BATCHES = 6


def modules() -> list[str]:
    """Every ``life_model`` module except the tests and the ``__main__`` entry points, by dotted name."""
    names = []
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE)
        if rel.parts[0] == "tests" or "__pycache__" in rel.parts or path.name == "__main__.py":
            continue
        parts = ["life_model", *rel.with_suffix("").parts]
        if parts[-1] == "__init__":
            parts.pop()
        names.append(".".join(parts))
    return names


def _probe(items: list[str]) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(PACKAGE.parent), env.get("PYTHONPATH")]))
    done = subprocess.run(
        [sys.executable, "-c", _PROBE, json.dumps(items)],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )
    if done.returncode:
        raise AssertionError(f"the import probe failed:\n{done.stderr[-3000:]}")
    return json.loads(done.stdout.splitlines()[-1])


class TestImportIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items = modules() + list(LEGACY_PATHS)
        batches = [items[i::BATCHES] for i in range(BATCHES)]
        with ThreadPoolExecutor(BATCHES) as pool:
            results = list(pool.map(_probe, batches))
        cls.errors = {k: v for result in results for k, v in result["errors"].items()}
        cls.edges = {tuple(edge) for result in results for edge in result["edges"]}
        cls.cycles = {tuple(edge) for result in results for edge in result["cycles"]}

    def test_every_module_and_legacy_path_imports_afresh(self):
        self.assertEqual(self.errors, {}, "\n".join(self.errors.values()))

    def test_no_new_import_cycle(self):
        self.assertEqual(sorted(self.cycles - KNOWN_CYCLES), [], "an import reaches a module still initializing")

    def test_no_stale_known_cycle(self):
        self.assertEqual(sorted(KNOWN_CYCLES - self.cycles), [], "remove these cycles from KNOWN_CYCLES")

    def test_the_graph_is_recorded(self):
        importers = {importer for importer, _ in self.edges}
        self.assertIn("life_model", importers)
        self.assertIn(("life_model.countries.us", "life_model.countries.us.tax_system"), self.edges)
        self.assertGreater(len(modules()), 150)


if __name__ == "__main__":
    unittest.main()
