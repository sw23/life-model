# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The neutral audit: code outside the country packs names no country.

Every module under ``life_model`` except the packs (``countries/<cc>/``) and the tests is scanned for three kinds of
violation, each keyed by its module, the module-level function or class it sits in (``<module>`` for module-level
code), its kind and its target:

* ``import``: an import of a pack, or of U.S. code that lives outside the U.S. pack (:func:`is_us_located`),
  including an alias module's target (``alias_module(__name__, "<new path>")``, :mod:`life_model._aliases`);
* ``literal``: a code literal equal to a registered country or currency code (a docstring or other bare string
  statement is prose and allowed);
* ``config``: a read of a country's config: ``model.config``, ``year_config``, ``config_for_year``,
  ``tax_params_for_year``, the ``tax_years`` table or ``tax_year(...)`` of a config or a model (an instalment's
  ``tax_year`` field is not one), or a country-only section (``tax``,
  ``social_security``, ``retirement``, ``healthcare``) of anything named like a config other than the neutral
  ``base_config`` (whose ``healthcare`` holds only medical inflation), or anything but the container's own
  attributes (:data:`CONTAINER_READS`) off the model's ``financial_config``, whose sections are the U.S. tree's.

Neutral code reaches a country through the registry (:mod:`life_model.countries`) and reads the neutral config
through ``model.base_config``, ``model.country_config(cc)`` and ``model.year_config_for(cc, year)`` with a code it was
given.

The violations found are compared with :data:`~.neutral_audit_allowlist.ALLOWLIST`, which may only shrink: a
violation it does not list fails, and so does a line that no longer matches (a lower count or a fixed violation).
"""

import ast
import re
import unittest
from collections import Counter
from pathlib import Path

from ..countries import is_test_only, known_countries
from .neutral_audit_allowlist import ALLOWLIST

PACKAGE = Path(__file__).resolve().parents[1]

#: A pack's directory (``countries/us/``); ``countries/treaties/`` is neutral.
PACK_DIR = re.compile(r"^countries/[a-z]{2}/")

#: Attributes whose read is a read of a country's config.
CONFIG_READS = frozenset({"year_config", "config_for_year", "tax_params_for_year"})

#: Attributes whose read off a config or a model is a read of a country's year table.
TABLE_READS = frozenset({"tax_years", "tax_year"})

#: Config sections that only a country's tree has.
COUNTRY_SECTIONS = frozenset({"tax", "social_security", "retirement", "healthcare"})

#: What neutral code may read off ``model.financial_config``: the container itself (its neutral base, the scenario
#: and its country configs). Its sections, ``model``, ``for_year`` and the ``get_*`` helpers read the tree.
CONTAINER_READS = frozenset(
    {"base", "scenario", "country_models", "loaded", "config_file", "apply_scenario", "reset_to_defaults"}
)

_US_LOCATED = re.compile(
    r"^life_model\.(?:"
    r"tax\.(?!income$|brackets$)\w+"
    r"|account\.(?:job401k|traditional_IRA|roth_IRA|hsa|inherited)"
    r"|dependents\.plan529|insurance\.social_security|healthcare\.medicare|limits"
    r"|people\.(?:tax_unit|mortality)|reconciliation|work\.payroll"
    r"|services\.(?:payment_service|tax_calculation_service)"
    r"|countries\.(?!treaties\b)[a-z]{2}(?:\.[\w.]+)?"
    r")$"
)


def is_us_located(module: str) -> bool:
    """Whether ``module`` (a dotted name) is a pack, or U.S. code that lives outside the U.S. pack.

    The U.S. code outside the pack: the U.S. return engine in ``life_model.tax`` (all of it except the shared
    ``income`` and ``brackets``), the U.S. account classes, the 529 plan, Social Security, Medicare, ``limits``,
    ``people.tax_unit``, ``people.mortality``, reconciliation with the filed forms (``reconciliation``), the U.S.
    single-person services (``services.payment_service``, ``services.tax_calculation_service``) and the U.S. payroll
    deductions (``work.payroll``).
    """
    return bool(_US_LOCATED.match(module))


def country_codes() -> frozenset[str]:
    """The registered countries' and their currencies' codes (stub countries a test registered excluded)."""
    real = [c for c in known_countries() if not is_test_only(c.code)]
    return frozenset({c.code for c in real} | {c.currency.code for c in real})


def neutral_modules(root: Path = PACKAGE) -> list[str]:
    """Every module under ``root`` the audit scans, as a path relative to it."""
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("tests/") or PACK_DIR.match(rel) or "__pycache__" in rel:
            continue
        found.append(rel)
    return found


def module_name(rel: str) -> str:
    """The dotted module name of ``rel`` (``people/person.py`` -> ``life_model.people.person``)."""
    parts = rel.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(["life_model", *parts])


def _imported(node: ast.Import | ast.ImportFrom, rel: str, root: Path) -> list[str]:
    """The modules an import statement in ``rel`` imports (``from X import y`` imports ``X.y`` when it is a module)."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level:
        package = module_name(rel).split(".")
        if not rel.endswith("__init__.py"):
            package.pop()
        package = package[: len(package) - (node.level - 1)]
        base = ".".join(package + ([node.module] if node.module else []))
    else:
        base = node.module or ""
    names = []
    for alias in node.names:
        sub = f"{base}.{alias.name}"
        path = root.joinpath(*sub.split(".")[1:])
        names.append(sub if path.with_suffix(".py").exists() or (path / "__init__.py").exists() else base)
    return names


def _alias_target(node: ast.AST) -> ast.Constant | None:
    """The new path of an ``alias_module(__name__, "<new path>")`` call (the module it imports), else None."""
    if not isinstance(node, ast.Call) or len(node.args) < 2:
        return None
    func = node.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
    target = node.args[1]
    if name == "alias_module" and isinstance(target, ast.Constant) and isinstance(target.value, str):
        return target
    return None


def _config_name(node: ast.expr) -> str:
    """The name an expression ends in, through calls (``model.config_for_year(y)`` -> ``config_for_year``)."""
    while isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _reads_model_config(node: ast.Attribute, rel: str) -> bool:
    """``model.config`` / ``x.model.config``, or the model's own ``self.config`` in ``model.py``."""
    if node.attr != "config":
        return False
    owner = node.value
    if isinstance(owner, ast.Name):
        return owner.id == "model" or (owner.id == "self" and rel == "model.py")
    return isinstance(owner, ast.Attribute) and owner.attr == "model"


def scan_source(text: str, rel: str, codes: frozenset[str], root: Path = PACKAGE) -> Counter:
    """The violations in module ``rel``'s source: ``(rel, scope, kind, target) -> count``."""
    tree = ast.parse(text)
    prose = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }
    found: Counter = Counter()
    for top in tree.body:
        named = isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        scope = top.name if named else "<module>"
        inner_reads = set()  # the config expression under a country-only section, counted once as the section
        nodes = list(ast.walk(top))
        aliased = set()  # an alias module's target, counted as an import and not as a literal
        for node in nodes:
            target = _alias_target(node)
            if target is not None:
                aliased.add(id(node.args[1]))
                if is_us_located(target.value):
                    found[(rel, scope, "import", target.value)] += 1
        for node in nodes:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for module in sorted(set(_imported(node, rel, root))):
                    if is_us_located(module):
                        found[(rel, scope, "import", module)] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in aliased:
                if node.value in codes and id(node) not in prose:
                    found[(rel, scope, "literal", node.value)] += 1
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and node.attr in COUNTRY_SECTIONS
                and "config" in _config_name(node.value)
                and _config_name(node.value) != "base_config"
            ):
                found[(rel, scope, "config", f"config.{node.attr}")] += 1
                owner = node.value
                while isinstance(owner, ast.Call):
                    owner = owner.func
                inner_reads.add(id(owner))
        for node in nodes:
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and id(node) not in inner_reads:
                owner = _config_name(node.value)
                if node.attr in CONFIG_READS or (node.attr in TABLE_READS and ("config" in owner or owner == "model")):
                    found[(rel, scope, "config", node.attr)] += 1
                elif _reads_model_config(node, rel):
                    found[(rel, scope, "config", "model.config")] += 1
                elif (
                    isinstance(node.value, ast.Attribute)
                    and node.value.attr == "financial_config"
                    and node.attr not in CONTAINER_READS
                    and node.attr not in COUNTRY_SECTIONS
                ):
                    found[(rel, scope, "config", f"financial_config.{node.attr}")] += 1
    return found


def scan(root: Path = PACKAGE, codes: frozenset[str] | None = None) -> Counter:
    """Every violation in the modules the audit scans."""
    codes = country_codes() if codes is None else codes
    found: Counter = Counter()
    for rel in neutral_modules(root):
        found.update(scan_source((root / rel).read_text(encoding="utf-8"), rel, codes, root))
    return found


def _line(key: tuple, count: int) -> str:
    rel, scope, kind, target = key
    return f'    ("{rel}", "{scope}", "{kind}", "{target}", {count}, "<reason>"),'


class TestNeutralAudit(unittest.TestCase):
    """The modules outside the packs hold no violation the allowlist does not list, and it lists no fixed one."""

    @classmethod
    def setUpClass(cls):
        cls.found = scan()

    def test_no_new_violation(self):
        allowed = {entry[:4]: entry[4] for entry in ALLOWLIST}
        new = {key: count for key, count in self.found.items() if count > allowed.get(key, 0)}
        self.assertEqual(
            new,
            {},
            "neutral code names a country; reach it through the registry instead:\n"
            + "\n".join(_line(key, count) for key, count in sorted(new.items())),
        )

    def test_no_stale_allowlist_line(self):
        stale = {entry[:4]: entry[4] for entry in ALLOWLIST if self.found.get(entry[:4], 0) < entry[4]}
        self.assertEqual(
            stale,
            {},
            "the allowlist only shrinks: lower these counts to what is found, or delete the lines found 0 times:\n"
            + "\n".join(f"{key}: found {self.found.get(key, 0)}" for key in sorted(stale)),
        )

    def test_allowlist_lines_are_unique_sorted_and_explained(self):
        keys = [entry[:4] for entry in ALLOWLIST]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys, sorted(keys))
        for entry in ALLOWLIST:
            with self.subTest(entry=entry[:4]):
                self.assertEqual(len(entry), 6)
                self.assertIn(entry[2], ("import", "literal", "config"))
                self.assertGreater(entry[4], 0)
                self.assertTrue(entry[5].strip())


class TestScanner(unittest.TestCase):
    """The scanner finds each kind of violation and nothing else (the audit is not vacuous)."""

    CODES = frozenset({"US", "USD", "ZZ"})

    def _scan(self, text: str, rel: str = "people/sample.py") -> dict:
        return dict(scan_source(text, rel, self.CODES))

    def test_scope_covers_the_packages_but_not_the_packs_or_tests(self):
        modules = neutral_modules()
        for rel in ("model.py", "people/person.py", "countries/__init__.py", "countries/treaties/__init__.py"):
            self.assertIn(rel, modules)
        self.assertFalse([rel for rel in modules if rel.startswith(("tests/", "countries/us/", "countries/ca/"))])

    def test_imports_of_packs_and_us_located_code(self):
        found = self._scan(
            "from ..countries.us import filing_unit\n"
            "from ..countries import get_country\n"
            "from ..countries.treaties import Treaty\n"
            "from ..tax.federal import FilingStatus\n"
            "from ..tax.income import IncomeType\n"
            "import life_model.reconciliation\n"
            "def f():\n"
            "    from ..services import payment_service\n"
        )
        self.assertEqual(
            found,
            {
                ("people/sample.py", "<module>", "import", "life_model.countries.us.filing_unit"): 1,
                ("people/sample.py", "<module>", "import", "life_model.tax.federal"): 1,
                ("people/sample.py", "<module>", "import", "life_model.reconciliation"): 1,
                ("people/sample.py", "f", "import", "life_model.services.payment_service"): 1,
            },
        )

    def test_an_alias_modules_target_is_an_import(self):
        found = self._scan(
            '"""``life_model.people.sample`` is the U.S. module."""\n'
            "from .._aliases import alias_module\n"
            "alias_module(__name__, 'life_model.countries.us.sample')\n"
            "alias_module(__name__, 'life_model.people.other')\n"
        )
        self.assertEqual(found, {("people/sample.py", "<module>", "import", "life_model.countries.us.sample"): 1})

    def test_relative_imports_resolve_from_a_package(self):
        found = self._scan("from ..us import accounts\nfrom . import ca\n", rel="countries/sample/__init__.py")
        self.assertEqual(
            found, {("countries/sample/__init__.py", "<module>", "import", "life_model.countries.us.accounts"): 1}
        )
        self.assertEqual(
            self._scan("from . import us\n", rel="countries/__init__.py"),
            {("countries/__init__.py", "<module>", "import", "life_model.countries.us"): 1},
        )

    def test_code_literals_but_not_prose(self):
        found = self._scan(
            '"""Module docstring naming US and USD."""\n'
            "DEFAULT = 'US'\n"
            "class A:\n"
            '    """US."""\n'
            "    code: str = 'USD'\n"
            "    '''USD: an attribute docstring.'''\n"
            "    def f(self, c):\n"
            "        return c == 'ZZ' or c in ('US', 'CA', 'us')\n"
        )
        self.assertEqual(
            found,
            {
                ("people/sample.py", "<module>", "literal", "US"): 1,
                ("people/sample.py", "A", "literal", "USD"): 1,
                ("people/sample.py", "A", "literal", "ZZ"): 1,
                ("people/sample.py", "A", "literal", "US"): 1,
            },
        )

    def test_country_config_reads(self):
        found = self._scan(
            "def f(model, unit, config, year):\n"
            "    a = model.config.economy\n"
            "    b = unit.model.config\n"
            "    c = model.year_config.accounts\n"
            "    d = model.config_for_year(year).tax.fica\n"
            "    e = config.social_security\n"
            "    g = model.tax_params_for_year(year)\n"
            "    h = config.tax_years\n"
            "    i = config.tax_year(year)\n"
            "    j = model.base_config.economy\n"
            "    n = model.base_config.healthcare.medical_inflation_premium\n"
            "    k = model.country_config(unit.country).economy\n"
            "    m = self.config.retirement\n"
            "    o = instalment.tax_year\n"
            "    model.config = None\n"
            "    p = model.financial_config.economy\n"
            "    q = unit.model.financial_config.model.economy\n"
            "    r = model.financial_config.tax\n"
            "    s = model.financial_config.base.economy\n"
            "    t = model.financial_config.scenario\n"
        )
        self.assertEqual(
            {key[3]: count for key, count in found.items()},
            {
                "model.config": 2,
                "year_config": 1,
                "config.tax": 2,
                "config.social_security": 1,
                "tax_params_for_year": 1,
                "tax_years": 1,
                "tax_year": 1,
                "config.retirement": 1,
                "financial_config.economy": 1,
                "financial_config.model": 1,
            },
        )

    def test_own_config_is_not_the_model_config(self):
        self.assertEqual(self._scan("class FxService:\n    def rate(self):\n        return self.config.pairs\n"), {})
        self.assertEqual(
            self._scan("class LifeModel:\n    def f(self):\n        return self.config.economy\n", rel="model.py"),
            {("model.py", "LifeModel", "config", "model.config"): 1},
        )

    def test_us_located_modules(self):
        for module in (
            "life_model.tax.federal",
            "life_model.account.job401k",
            "life_model.dependents.plan529",
            "life_model.insurance.social_security",
            "life_model.healthcare.medicare",
            "life_model.limits",
            "life_model.people.tax_unit",
            "life_model.people.mortality",
            "life_model.reconciliation",
            "life_model.services.tax_calculation_service",
            "life_model.services.payment_service",
            "life_model.countries.us",
            "life_model.countries.ca.features",
        ):
            self.assertTrue(is_us_located(module), module)
        for module in (
            "life_model.tax",
            "life_model.tax.income",
            "life_model.tax.brackets",
            "life_model.countries",
            "life_model.countries.treaties",
            "life_model.account.registered",
            "life_model.people.person",
            "life_model.services.debt_service",
            "life_model.spec.actuals",
        ):
            self.assertFalse(is_us_located(module), module)

    def test_codes_are_the_registered_countries_and_currencies(self):
        codes = country_codes()
        self.assertTrue({"US", "USD", "CA", "CAD"} <= codes)
        self.assertFalse({c for c in codes if c.startswith("Z")})


if __name__ == "__main__":
    unittest.main()
