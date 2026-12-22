# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The package's layers: ``adviser`` < ``intake`` < ``lab``. A layer imports itself and the ones below it, never one
above, wherever the import is written (a late import inside a function counts)."""

import ast
import subprocess
import sys
import unittest

from planning.paths import PACKAGE, REPO

BELOW = {"adviser": {"adviser"}, "intake": {"intake", "adviser"}, "lab": {"lab", "intake", "adviser"}}
#: Libraries of the language model that reads descriptions, loaded only when it is used.
HEAVY = ("torch", "transformers", "peft")


def _imports(path):
    """``(line, dotted module)`` of every import of this package in the file at ``path``."""
    package = ("planning", *path.relative_to(PACKAGE).parent.parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else ()
            module = ".".join((*base, *((node.module,) if node.module else ())))
            for alias in node.names:
                yield node.lineno, f"{module}.{alias.name}"


class TestLayers(unittest.TestCase):
    def test_a_layer_never_imports_one_above_it(self):
        wrong = []
        for layer, allowed in BELOW.items():
            for path in sorted((PACKAGE / layer).rglob("*.py")):
                for line, module in _imports(path):
                    parts = module.split(".")
                    if parts[0] == "planning" and len(parts) > 1 and parts[1] in {*BELOW, "tests"} - allowed:
                        wrong.append(f"{path.relative_to(REPO)}:{line} imports {module}")
        self.assertEqual(wrong, [])

    def test_every_module_belongs_to_a_layer(self):
        loose = {p.name for p in PACKAGE.glob("*.py")} - {"__init__.py", "paths.py"}
        self.assertEqual(loose, set())

    def test_importing_the_adviser_and_the_intake_loads_no_language_model_library(self):
        code = (
            "import sys, planning.adviser.advise, planning.adviser.levers.catalogue, planning.adviser.policies, "
            f"planning.intake.session; print([m for m in {HEAVY!r} if m in sys.modules])"
        )
        run = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout.strip(), "[]")
