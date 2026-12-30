# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Alias modules: every old import path of a moved module is the module at its new path.

An alias module (:mod:`life_model._aliases`) holds its docstring, the import of ``alias_module`` and one call, nothing
else. Importing the old path gives the new module object itself, so its private names, ``is`` identity and
``unittest.mock.patch`` through the old path all hold, in whichever order the two paths are first imported.
"""

import ast
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import warnings
from collections.abc import Iterable
from pathlib import Path
from unittest import mock

from .. import _aliases, base_classes, policies
from .._aliases import alias_module
from ..config import models
from ..tax import income

PACKAGE = Path(__file__).resolve().parents[1]

#: Every moved module's old import path and its new one.
MOVED = {
    "life_model.healthcare.medicare": "life_model.countries.us.agents.medicare",
    "life_model.insurance.social_security": "life_model.countries.us.agents.social_security",
    "life_model.account.hsa": "life_model.countries.us.agents.hsa",
    "life_model.account.inherited": "life_model.countries.us.agents.inherited",
    "life_model.account.job401k": "life_model.countries.us.agents.job401k",
    "life_model.account.roth_IRA": "life_model.countries.us.agents.roth_ira",
    "life_model.account.traditional_IRA": "life_model.countries.us.agents.traditional_ira",
    "life_model.dependents.plan529": "life_model.countries.us.agents.plan529",
    "life_model.limits": "life_model.countries.us.accounts",
    "life_model.people.mortality": "life_model.countries.us.mortality",
    "life_model.people.tax_unit": "life_model.countries.us.tax_unit",
    "life_model.tax.amt": "life_model.countries.us.tax.amt",
    "life_model.tax.credits": "life_model.countries.us.tax.credits",
    "life_model.tax.deductions": "life_model.countries.us.tax.deductions",
    "life_model.tax.federal": "life_model.countries.us.tax.federal",
    "life_model.tax.fica": "life_model.countries.us.tax.fica",
    "life_model.tax.household": "life_model.countries.us.tax.household",
    "life_model.tax.payments": "life_model.countries.us.tax.payments",
    "life_model.tax.ptc": "life_model.countries.us.tax.ptc",
    "life_model.tax.qbi": "life_model.countries.us.tax.qbi",
    "life_model.tax.return_record": "life_model.countries.us.tax.return_record",
    "life_model.tax.self_employment": "life_model.countries.us.tax.self_employment",
    "life_model.tax.state": "life_model.countries.us.tax.state",
    "life_model.tax.tax": "life_model.countries.us.tax.tax",
    "life_model.reconciliation": "life_model.countries.us.reconcile.reconciliation",
    "life_model.work.payroll": "life_model.countries.us.payroll_deductions",
    "life_model.services.payment_service": "life_model.countries.us.services.payment_service",
    "life_model.services.tax_calculation_service": "life_model.countries.us.services.tax_calculation_service",
}

#: Every moved name a remaining module still answers: ``{old module: (new module, names)}``. ``life_model.FilingStatus``
#: is a top-level name, which stays and never warns.
MOVED_NAMES = {
    "life_model.base_classes": ("life_model.countries.us.agents.base", base_classes._US_BASES),
    "life_model.config.financial_config": ("life_model.countries.us.config", ("YEAR_ONLY_FEDERAL_FIELDS",)),
    "life_model.config.models": ("life_model.countries.us.config", sorted(models._US_MODELS)),
    "life_model.dependents": ("life_model.countries.us.agents.plan529", ("Plan529",)),
    "life_model.healthcare": ("life_model.countries.us.agents.medicare", ("Medicare",)),
    "life_model.housing.home": ("life_model.countries.us.person_rules", ("qualified_residence_interest",)),
    "life_model.policies": ("life_model.countries.us.policies", sorted(policies._US_POLICIES)),
    "life_model.tax.income": ("life_model.countries.us.income_rules", sorted(income._LEGACY_NAMES)),
}


def _module_name(rel: Path) -> str:
    parts = ["life_model", *rel.with_suffix("").parts]
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _alias_call(node: ast.stmt) -> ast.Call | None:
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        func = node.value.func
        if isinstance(func, ast.Name) and func.id == "alias_module":
            return node.value
    return None


def alias_files(root: Path = PACKAGE) -> dict[str, Path]:
    """Every module under ``root`` (tests excepted) that calls ``alias_module``: ``{old path: file}``."""
    found = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] == "tests" or "__pycache__" in rel.parts or rel.name == "_aliases.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(_alias_call(node) for node in ast.walk(tree) if isinstance(node, ast.stmt)):
            found[_module_name(rel)] = path
    return found


def alias_target(path: Path) -> str:
    """The new path an alias module names."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        call = _alias_call(node)
        if call is not None:
            return call.args[1].value  # type: ignore[attr-defined]
    raise AssertionError(f"{path} calls no alias_module")


def _own_callable(module) -> str:
    """A function or class the module defines itself, else a public one it holds (to patch through the old path)."""
    named = sorted(vars(module).items())
    for name, value in named:
        if callable(value) and getattr(value, "__module__", None) == module.__name__:
            return name
    for name, value in named:
        if callable(value) and not name.startswith("_") and not isinstance(value, type(module)):
            return name
    raise AssertionError(f"{module.__name__} holds no function or class")


class TestAliasModuleFiles(unittest.TestCase):
    """Each alias module is a file of the expected shape, naming the new path."""

    def test_the_moved_paths_are_the_alias_modules(self):
        self.assertEqual({old: alias_target(path) for old, path in alias_files().items()}, MOVED)

    def test_an_alias_module_holds_only_its_docstring_the_import_and_the_call(self):
        for old, path in alias_files().items():
            with self.subTest(old=old):
                body = ast.parse(path.read_text(encoding="utf-8")).body
                self.assertEqual(len(body), 3, "a docstring, the import and the call, nothing else")
                docstring, imported, call = body
                self.assertEqual(
                    ast.get_docstring(ast.Module(body=[docstring], type_ignores=[])),
                    f"``{old}`` is :mod:`{MOVED[old]}` (the same module).",
                )
                self.assertIsInstance(imported, ast.ImportFrom)
                assert isinstance(imported, ast.ImportFrom)
                package_depth = len(old.split(".")) - 1
                self.assertEqual((imported.module, imported.level), ("_aliases", package_depth))
                self.assertEqual([alias.name for alias in imported.names], ["alias_module"])
                found = _alias_call(call)
                assert found is not None
                self.assertEqual(len(found.args), 2)
                self.assertIsInstance(found.args[0], ast.Name)
                self.assertEqual(found.args[0].id, "__name__")  # type: ignore[attr-defined]
                self.assertEqual({keyword.arg for keyword in found.keywords} - {"deprecated_in"}, set())

    def test_a_new_path_is_a_module_of_its_own(self):
        aliases = alias_files()
        for old, new in MOVED.items():
            with self.subTest(old=old):
                self.assertNotIn(new, aliases)
                self.assertTrue(importlib.util.find_spec(new).origin.endswith(".py"))  # type: ignore[union-attr]


class TestAliasIdentity(unittest.TestCase):
    """Through the old path, the new module itself: identity, private names and patching."""

    def test_the_old_path_is_the_new_module(self):
        for old, new in MOVED.items():
            with self.subTest(old=old):
                module = importlib.import_module(new)
                self.assertIs(importlib.import_module(old), module)
                self.assertIs(sys.modules[old], module)
                parent, _, name = old.rpartition(".")
                self.assertIs(getattr(sys.modules[parent], name), module)
                self.assertEqual(module.__name__, new)

    def test_every_name_imports_through_the_old_path(self):
        for old, new in MOVED.items():
            with self.subTest(old=old):
                module = importlib.import_module(new)
                for name in sorted(name for name in vars(module) if not name.startswith("__")):
                    # What ``from <old> import <name>`` runs.
                    found = getattr(__import__(old, fromlist=[name]), name)
                    self.assertIs(found, getattr(module, name), name)

    def test_patching_through_the_old_path_patches_the_new_module(self):
        for old, new in MOVED.items():
            with self.subTest(old=old):
                module = importlib.import_module(new)
                name = _own_callable(module)
                original = getattr(module, name)
                with mock.patch(f"{old}.{name}") as patched:
                    self.assertIs(getattr(module, name), patched)
                with mock.patch.object(importlib.import_module(old), name) as patched:
                    self.assertIs(getattr(module, name), patched)
                self.assertIs(getattr(module, name), original)


class TestLazyReExports(unittest.TestCase):
    """A module that kept its neutral part answers the moved part's names under their legacy path: the same objects,
    imported from the U.S. pack on first use (a module ``__getattr__``)."""

    def test_the_us_config_models_answer_under_config_models(self):
        from ..countries.us import config

        defined = {
            name
            for name, value in vars(config).items()
            if not name.startswith("_") and getattr(value, "__module__", None) == config.__name__
        }
        self.assertLessEqual(defined, set(config.__all__))
        self.assertEqual(models._US_MODELS, frozenset(config.__all__))
        for name in config.__all__:
            with self.subTest(name=name):
                self.assertNotIn(name, vars(models))
                self.assertIs(getattr(models, name), getattr(config, name))
                self.assertIs(
                    getattr(__import__("life_model.config.models", fromlist=[name]), name), getattr(config, name)
                )

    def test_every_moved_name_warns_and_is_the_new_object(self):
        for old, (new, names) in MOVED_NAMES.items():
            for name in names:
                with self.subTest(old=old, name=name), warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    found = getattr(importlib.import_module(old), name)
                    self.assertIs(found, getattr(importlib.import_module(new), name))
                    self.assertEqual(
                        [str(w.message) for w in caught],
                        [
                            f"{old}.{name} is deprecated since {_aliases.DEPRECATED_IN}; import {name} from {new} instead"
                        ],
                    )
                    self.assertEqual((caught[0].category, caught[0].filename), (DeprecationWarning, __file__))

    def test_moved_names_are_silent_while_the_switch_is_off(self):
        with mock.patch.object(_aliases, "DEPRECATED_IN", None), warnings.catch_warnings():
            warnings.simplefilter("error")
            for old, (_, names) in MOVED_NAMES.items():
                for name in names:
                    getattr(importlib.import_module(old), name)

    def test_the_top_level_filing_status_stays_without_a_warning(self):
        import life_model

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertEqual(life_model.FilingStatus.__name__, "FilingStatus")

    def test_another_name_is_not_answered(self):
        with self.assertRaises(AttributeError):
            models.NoSuchConfig  # noqa: B018
        with self.assertRaises(AttributeError):
            models.__path__  # noqa: B018


#: Test files that still import old paths. Take a file off once it uses the new ones.
OLD_PATH_TESTS = {"tests/test_ca_pack.py", "tests/test_household_goldens.py"}


def old_path_imports(files: Iterable[Path]) -> list[str]:
    """Each import of a moved module or name by its old path in ``files``: ``"<file>:<line> <old path>"``."""
    old_paths = set(MOVED) | {f"{old}.{name}" for old, (_, names) in MOVED_NAMES.items() for name in names}
    found = []
    for path in sorted(files):
        rel = path.relative_to(PACKAGE)
        package = ["life_model", *rel.parts[:-1]]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported = {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                base = package[: len(package) - node.level + 1] if node.level else []
                module = ".".join([*base, *([node.module] if node.module else [])])
                imported = {module, *(f"{module}.{alias.name}" for alias in node.names)}
            else:
                continue
            found += [f"{rel.as_posix()}:{node.lineno} {name}" for name in sorted(imported & old_paths)]
    return found


class TestTheProjectUsesTheNewPaths(unittest.TestCase):
    """Neither the package nor its tests import a moved module or name by its old path: only a user's own code gets the
    warnings, and the old paths can be removed without touching the tests."""

    def test_no_module_imports_an_old_path(self):
        files = set(PACKAGE.rglob("*.py")) - set((PACKAGE / "tests").rglob("*.py")) - set(alias_files().values())
        self.assertEqual(old_path_imports(files), [])

    def test_no_test_imports_an_old_path(self):
        files = set((PACKAGE / "tests").rglob("*.py")) - {PACKAGE / name for name in OLD_PATH_TESTS}
        self.assertEqual(old_path_imports(files), [])


_FRESH = r"""
import importlib, json, sys

moved = json.loads(sys.argv[1])
errors = []


def forget():
    for name in [m for m in sys.modules if m == "life_model" or m.startswith("life_model.")]:
        del sys.modules[name]


for old, new in moved.items():
    for first, second in ((old, new), (new, old)):
        forget()
        a = importlib.import_module(first)
        b = importlib.import_module(second)
        parent, _, name = old.rpartition(".")
        if not (a is b and sys.modules[old] is sys.modules[new] and getattr(sys.modules[parent], name) is a):
            errors.append(f"{first} then {second}")
print(json.dumps(errors))
"""


class TestAliasInAFreshInterpreter(unittest.TestCase):
    """Importing the old path first, or the new path first, gives one module."""

    def test_either_import_order(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(PACKAGE.parent), env.get("PYTHONPATH")]))
        done = subprocess.run(
            [sys.executable, "-c", _FRESH, json.dumps(MOVED)],
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        self.assertEqual(json.loads(done.stdout.splitlines()[-1]), [])


class TestAliasHelper(unittest.TestCase):
    """``alias_module`` itself: a ``DeprecationWarning`` while the switch is set, silent without it."""

    OLD = "life_model._alias_probe"

    def tearDown(self):
        sys.modules.pop(self.OLD, None)
        _aliases.ALIASES.pop(self.OLD, None)
        import life_model

        if hasattr(life_model, "_alias_probe"):
            delattr(life_model, "_alias_probe")

    def test_silent_while_the_switch_is_off(self):
        with (
            mock.patch.object(_aliases, "DEPRECATED_IN", None),
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("always")
            module = alias_module(self.OLD, "life_model.currency")
        self.assertEqual(caught, [])
        self.assertIs(module, importlib.import_module("life_model.currency"))
        self.assertIs(sys.modules[self.OLD], module)
        self.assertEqual(_aliases.ALIASES[self.OLD], "life_model.currency")

    def test_the_switch_makes_every_alias_warn(self):
        with (
            mock.patch.object(_aliases, "DEPRECATED_IN", "9.9"),
            self.assertWarnsRegex(
                DeprecationWarning, r"life_model\._alias_probe is deprecated since 9\.9; import life_model\.currency"
            ),
        ):
            alias_module(self.OLD, "life_model.currency")

    def test_an_alias_can_name_its_own_release(self):
        with self.assertWarnsRegex(DeprecationWarning, "deprecated since 8.1"):
            alias_module(self.OLD, "life_model.currency", deprecated_in="8.1")

    def test_the_warning_points_at_the_importer(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder, "aliasprobe")
            package.mkdir()
            (package / "__init__.py").write_text("")
            (package / "new.py").write_text("VALUE = 1\n")
            (package / "old.py").write_text(
                "from life_model._aliases import alias_module\n\nalias_module(__name__, 'aliasprobe.new')\n"
            )
            sys.path.insert(0, folder)
            try:
                with (
                    mock.patch.object(_aliases, "DEPRECATED_IN", "9.9"),
                    warnings.catch_warnings(record=True) as caught,
                ):
                    warnings.simplefilter("always")
                    import aliasprobe.old  # type: ignore[import-not-found]
                self.assertEqual(aliasprobe.old.VALUE, 1)
                self.assertEqual([Path(w.filename).name for w in caught], [Path(__file__).name])
            finally:
                sys.path.remove(folder)
                for name in [m for m in sys.modules if m == "aliasprobe" or m.startswith("aliasprobe.")]:
                    del sys.modules[name]
                _aliases.ALIASES.pop("aliasprobe.old", None)


GUIDE = PACKAGE.parents[1] / "docs" / "migrating-python.md"

#: Modules whose ``__getattr__`` answers something other than a name on its way out (``life_model.FilingStatus`` stays).
NOT_MOVED = {"life_model", "life_model.invariants", "life_model.spec.schema", "life_model.tools"}


@unittest.skipUnless(GUIDE.is_file(), "the docs are not installed")
class TestMigrationGuide(unittest.TestCase):
    """``docs/migrating-python.md`` lists every old import path, and its commands rewrite them all."""

    def setUp(self):
        self.text = GUIDE.read_text(encoding="utf-8")

    def _section(self, heading: str) -> str:
        return re.split(r"\n##+ ", self.text.split(f"\n### {heading}\n", 1)[1], maxsplit=1)[0]

    def _rewrite(self, text: str) -> str:
        """``text`` after the guide's ``sed`` rules, whose patterns Python reads the same way."""
        rules = self._section("Rewrite the module paths").split("```sed\n", 1)[1].split("```", 1)[0].splitlines()
        self.assertTrue(rules)
        for rule in rules:
            command, pattern, replacement, flags = rule.split("/")
            self.assertEqual((command, flags), ("s", "g"), rule)
            text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
        return text

    def test_the_module_table_lists_every_moved_module(self):
        rows = re.findall(r"^\| `(life_model[\w.]+)` \| `(life_model[\w.]+)` \|$", self.text, re.MULTILINE)
        self.assertEqual(len(rows), len(MOVED))
        self.assertEqual(dict(rows), MOVED)

    def test_the_name_table_lists_every_moved_name(self):
        section = self._section("Names that moved")
        config_names = set(re.split(r",\s+", section.split("```text\n", 1)[1].split("```", 1)[0].strip()))
        found = {}
        for old, names, new in re.findall(r"^\| `([\w.]+)` \| (.+) \| `([\w.]+)` \|$", section, re.MULTILINE):
            found[old] = (new, set(re.findall(r"`(\w+)`", names)) or config_names)
        self.assertEqual(found, {old: (new, set(names)) for old, (new, names) in MOVED_NAMES.items()})

    def test_every_lazy_re_export_is_known(self):
        """A module that answers names of the U.S. pack is in ``MOVED_NAMES``, or is one that moves no name."""
        lazy = {
            _module_name(path.relative_to(PACKAGE))
            for path in PACKAGE.rglob("*.py")
            if path.relative_to(PACKAGE).parts[0] not in ("tests", "countries")
            and any(
                isinstance(node, ast.FunctionDef) and node.name == "__getattr__"
                for node in ast.parse(path.read_text(encoding="utf-8")).body
            )
        }
        self.assertEqual(lazy - set(MOVED_NAMES), NOT_MOVED)

    def test_the_rules_rewrite_every_moved_module(self):
        for old, new in MOVED.items():
            for before in (
                "from {} import name",
                "import {}",
                "import {} as short",
                "{}.name()",
                'mock.patch("{}.name")',
                "import {}, {}",
            ):
                with self.subTest(old=old, before=before):
                    after = self._rewrite(before.replace("{}", old) + "\n")
                    self.assertEqual(after, before.replace("{}", new) + "\n")
                    self.assertEqual(self._rewrite(after), after, "running the rules twice changes nothing more")

    def test_the_rules_leave_other_paths_alone(self):
        for path in (
            "life_model.tax.income",
            "life_model.tax.brackets",
            "life_model.tax.taxes",
            "life_model.account.bank",
            "life_model.people.person",
            "life_model.limits_of_mine",
            *MOVED_NAMES,
        ):
            with self.subTest(path=path):
                self.assertEqual(self._rewrite(f"from {path} import name"), f"from {path} import name")

    def test_the_searches_find_each_import_the_rules_leave(self):
        modules, names = re.findall(r"git grep -nE '([^']+)'", self._section("Change the rest by hand"))
        for old in MOVED:
            package, _, name = old.rpartition(".")
            with self.subTest(old=old):
                self.assertRegex(f"from {package} import {name}", modules)
        for old in MOVED_NAMES:
            with self.subTest(old=old):
                self.assertRegex(f"from {old} import name", names)

    def test_the_examples_run(self):
        for block in re.findall(r"```python\n(.*?)```", self.text.split("## Classes and arguments")[0], re.DOTALL):
            before, after = ({}, {})
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                exec(block.split("# After")[0], before)  # noqa: S102
            exec(block.split("# After")[1], after)  # noqa: S102
            before["roth_ira"] = before.pop("roth_IRA", None)
            after.setdefault("roth_ira", None)
            for name in set(after) - {"__builtins__"}:
                with self.subTest(name=name):
                    self.assertIs(after[name], before[name])


if __name__ == "__main__":
    unittest.main()
