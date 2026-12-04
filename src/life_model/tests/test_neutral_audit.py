# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The neutral audit: code outside the country packs names no country.

Every module under ``life_model`` except the packs (``countries/<cc>/``) and the tests is scanned for three kinds of
violation, each keyed by its module, the module-level function or class it sits in (``<module>`` for module-level
code), its kind and its target:

* ``import``: an import of a pack, or of U.S. code that lives outside the U.S. pack (:func:`is_us_located`),
  including an alias module's target (``alias_module(__name__, "<new path>")``, :mod:`life_model._aliases`), a
  dynamic import whose name the scanner can fold (``importlib.import_module(...)``, ``import_module(...)``,
  ``__import__(...)``; :func:`fold`), and a ``getattr``-family call whose name folds to a pack's subpackage name
  (``getattr(countries, "u" + "s")``);
* ``literal``: a code literal equal to a registered country or currency code, or a string expression that folds to
  one (``"U" + "S"``), counted once (a docstring or other bare string statement is prose and allowed);
* ``config``: a read of a country's config: ``model.config``, ``year_config``, ``config_for_year``,
  ``tax_params_for_year``, the ``tax_years`` table or ``tax_year(...)`` of a config or a model (an instalment's
  ``tax_year`` field is not one), or a country-only section (``tax``,
  ``social_security``, ``retirement``, ``healthcare``) of anything named like a config other than the neutral
  ``base_config`` (whose ``healthcare`` holds only medical inflation), or anything but the container's own
  attributes (:data:`CONTAINER_READS`) off the model's ``financial_config``, whose sections are the U.S. tree's.
  The same reads spelled with ``getattr``, ``hasattr``, ``setattr`` or ``delattr`` and a folded name count too, and
  so does a read off a plain name assigned the model (``m = self.model; m.config``) or its ``financial_config`` in
  the same module-level function or class.

Neutral code reaches a country through the registry (:mod:`life_model.countries`) and reads the neutral config
through ``model.base_config``, ``model.country_config(cc)`` and ``model.year_config_for(cc, year)`` with a code it was
given.

The violations found are compared with :data:`~.neutral_audit_allowlist.ALLOWLIST`, which may only shrink: a
violation it does not list fails, and so does a line that no longer matches (a lower count or a fixed violation).

**Tier B.** A second scan (:func:`scan_tier_b`) flags neutral code that uses a registered pack's legacy spelling on a
neutral class: an attribute read or write, or a ``getattr``-family call with a folded name, whose name is in a pack's
:class:`~life_model.people.country_profile.AliasTable` (``person.filing_status``, ``unit.agi()``). The legacy config
accessors (:data:`CONFIG_ALIASES`) are left to the config rule, and a name a neutral class also defines for itself
(:data:`~.neutral_audit_allowlist.TIER_B_SHARED`) cannot be told apart by its spelling. The uses found are compared
with :data:`~.neutral_audit_allowlist.TIER_B_ALLOWLIST`, which only shrinks.

**What the scans cannot see.** Both read the source, so they miss a name computed at run time (a variable, a format
with a non-constant field, a lookup in a table), the model reached through a container, an attribute, a parameter of
another name or another module-level scope, ``getattr`` or ``import_module`` under another name, and
``exec``/``eval``. They are a guard against the usual spellings, not a proof.
"""

import ast
import re
import unittest
from collections import Counter
from pathlib import Path

from ..countries import is_test_only, known_countries
from .neutral_audit_allowlist import ALLOWLIST, TIER_B_ALLOWLIST, TIER_B_SHARED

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


def fold(node: ast.AST) -> str | None:
    """The string an expression always evaluates to, when the scanner can tell: a string literal, ``+`` of such
    expressions, an f-string whose fields are such expressions, and ``.upper()``, ``.lower()`` or ``.strip()`` of one.
    None otherwise."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = fold(node.left), fold(node.right)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            part = fold(value.value) if isinstance(value, ast.FormattedValue) else fold(value)
            if part is None or (isinstance(value, ast.FormattedValue) and value.format_spec is not None):
                return None
            parts.append(part)
        return "".join(parts)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("upper", "lower", "strip")
        and not node.args
        and not node.keywords
    ):
        inner = fold(node.func.value)
        return None if inner is None else getattr(inner, node.func.attr)()
    return None


#: The builtins that read or write an attribute named by their second argument.
_ATTRIBUTE_CALLS = frozenset({"getattr", "hasattr", "setattr", "delattr"})


def _attribute_call(node: ast.AST) -> tuple[ast.expr, str] | None:
    """``(owner, name)`` of ``getattr(owner, name, ...)`` (or ``hasattr``, ``setattr``, ``delattr``) with a folded
    name, else None."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _ATTRIBUTE_CALLS):
        return None
    if len(node.args) < 2:
        return None
    name = fold(node.args[1])
    return None if name is None else (node.args[0], name)


def _argument(node: ast.Call, index: int, keyword: str) -> ast.expr | None:
    if len(node.args) > index:
        return node.args[index]
    return next((k.value for k in node.keywords if k.arg == keyword), None)


def _dynamic_import(node: ast.AST, rel: str) -> str | None:
    """The module an ``importlib.import_module(name, package)``, ``import_module(...)`` or ``__import__(name, ...,
    level)`` call imports, when its name folds to a string (a relative name resolved against a folded ``package``,
    else this module's package), else None."""
    if not isinstance(node, ast.Call) or not node.args:
        return None
    func = node.func
    called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
    if called not in ("import_module", "__import__"):
        return None
    name = fold(node.args[0])
    if name is None:
        return None
    level = len(name) - len(name.lstrip("."))
    if called == "__import__":
        given = _argument(node, 4, "level")
        if isinstance(given, ast.Constant) and isinstance(given.value, int) and given.value > 0:
            level = given.value
        package = None
    else:
        package_node = _argument(node, 1, "package")
        package = None if package_node is None else fold(package_node)
    if not level:
        return name
    if package is None:
        parts = module_name(rel).split(".")
        if not rel.endswith("__init__.py"):
            parts.pop()
        package = ".".join(parts)
    base = package.split(".")
    base = base[: len(base) - (level - 1)]
    rest = name.lstrip(".")
    return ".".join(base + ([rest] if rest else []))


def _model_aliases(nodes: list[ast.AST]) -> tuple[set[str], set[str]]:
    """The plain names assigned the model in one scope (``m = self.model``, ``m = model`` or another such name), and
    those assigned its ``financial_config`` (from the model, or from such a name)."""
    models: set[str] = set()
    containers: set[str] = set()
    assignments = []
    for node in nodes:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assignments.append((node.targets[0].id, node.value))
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name) and node.value:
            assignments.append((node.target.id, node.value))
    changed = True
    while changed:
        changed = False
        for target, value in assignments:
            if target not in models and _is_model(value, models):
                models.add(target)
                changed = True
            elif target not in containers and (
                (isinstance(value, ast.Attribute) and value.attr == "financial_config")
                or (isinstance(value, ast.Name) and value.id in containers)
            ):
                containers.add(target)
                changed = True
    return models, containers


def _is_model(node: ast.expr, models: set[str]) -> bool:
    """Whether ``node`` is the model: ``model``, ``<anything>.model`` or a name assigned it."""
    if isinstance(node, ast.Name):
        return node.id == "model" or node.id in models
    return isinstance(node, ast.Attribute) and node.attr == "model"


def _reads_model_config(node: ast.Attribute, rel: str, models: set[str] = frozenset()) -> bool:
    """``model.config`` / ``x.model.config`` (or a name assigned the model), or the model's own ``self.config`` in
    ``model.py``."""
    if node.attr != "config":
        return False
    owner = node.value
    if isinstance(owner, ast.Name) and owner.id == "self" and rel == "model.py":
        return True
    return _is_model(owner, models)


def _config_attribute(owner: ast.expr, name: str, rel: str, models: set[str], containers: set[str]) -> str | None:
    """The ``config`` target of reading attribute ``name`` off ``owner`` (the attribute rules of
    :func:`scan_source`), or None."""
    owner_name = _config_name(owner)
    configish = ("config" in owner_name or owner_name in containers) and owner_name != "base_config"
    if name in COUNTRY_SECTIONS and configish:
        return f"config.{name}"
    if name in CONFIG_READS:
        return name
    if name in TABLE_READS and ("config" in owner_name or owner_name in containers or _is_model(owner, models)):
        return name
    if name == "config" and (_is_model(owner, models) or (rel == "model.py" and owner_name == "self")):
        return "model.config"
    container = (isinstance(owner, ast.Attribute) and owner.attr == "financial_config") or (
        isinstance(owner, ast.Name) and owner.id in containers
    )
    if container and name not in CONTAINER_READS:
        return f"financial_config.{name}"
    return None


def pack_names() -> frozenset[str]:
    """The registered packs' subpackage names (``us``, ``ca``; stub countries a test registered excluded)."""
    return frozenset(c.code.lower() for c in known_countries() if not is_test_only(c.code))


def scan_source(
    text: str, rel: str, codes: frozenset[str], root: Path = PACKAGE, packs: frozenset[str] | None = None
) -> Counter:
    """The violations in module ``rel``'s source: ``(rel, scope, kind, target) -> count``."""
    packs = pack_names() if packs is None else packs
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
        models, containers = _model_aliases(nodes)
        aliased = set()  # an alias module's target, counted as an import and not as a literal
        folded = set()  # the parts of a folded string expression, counted once as the expression
        for node in nodes:
            target = _alias_target(node)
            if target is not None:
                aliased.add(id(node.args[1]))
                if is_us_located(target.value):
                    found[(rel, scope, "import", target.value)] += 1
        for node in nodes:
            if isinstance(node, ast.Call):
                module = _dynamic_import(node, rel)
                if module is not None and is_us_located(module):
                    found[(rel, scope, "import", module)] += 1
                attribute = _attribute_call(node)
                if attribute is not None:
                    owner, name = attribute
                    if name in packs:
                        found[(rel, scope, "import", f"life_model.countries.{name}")] += 1
                    else:
                        read = _config_attribute(owner, name, rel, models, containers)
                        if read is not None:
                            found[(rel, scope, "config", read)] += 1
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for module in sorted(set(_imported(node, rel, root))):
                    if is_us_located(module):
                        found[(rel, scope, "import", module)] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in aliased:
                if node.value in codes and id(node) not in prose and id(node) not in folded:
                    found[(rel, scope, "literal", node.value)] += 1
            elif isinstance(node, (ast.BinOp, ast.JoinedStr, ast.Call)) and id(node) not in folded:
                value = fold(node)
                if value is not None and not isinstance(node, ast.Constant):
                    folded.update(id(part) for part in ast.walk(node))
                    if value in codes:
                        found[(rel, scope, "literal", value)] += 1
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and node.attr in COUNTRY_SECTIONS
                and ("config" in _config_name(node.value) or _config_name(node.value) in containers)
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
                if node.attr in CONFIG_READS or (
                    node.attr in TABLE_READS
                    and ("config" in owner or owner in containers or _is_model(node.value, models))
                ):
                    found[(rel, scope, "config", node.attr)] += 1
                elif _reads_model_config(node, rel, models):
                    found[(rel, scope, "config", "model.config")] += 1
                elif (
                    (
                        (isinstance(node.value, ast.Attribute) and node.value.attr == "financial_config")
                        or (isinstance(node.value, ast.Name) and node.value.id in containers)
                    )
                    and node.attr not in CONTAINER_READS
                    and node.attr not in COUNTRY_SECTIONS
                ):
                    found[(rel, scope, "config", f"financial_config.{node.attr}")] += 1
    return found


def scan(root: Path = PACKAGE, codes: frozenset[str] | None = None) -> Counter:
    """Every violation in the modules the audit scans."""
    codes = country_codes() if codes is None else codes
    packs = pack_names()
    found: Counter = Counter()
    for rel in neutral_modules(root):
        found.update(scan_source((root / rel).read_text(encoding="utf-8"), rel, codes, root, packs))
    return found


def alias_names() -> dict[str, frozenset[str]]:
    """Every name in a registered pack's alias table (test-only stub countries excluded), with the neutral classes it is
    an alias on: the legacy spellings neutral code may not use."""
    found: dict[str, set[str]] = {}
    for country in known_countries():
        if is_test_only(country.code) or country.aliases is None:
            continue
        for class_name in country.aliases.class_names:
            for name in country.aliases.for_class(class_name):
                found.setdefault(name, set()).add(class_name)
    return {name: frozenset(classes) for name, classes in found.items()}


#: Alias names the Tier B scan leaves to the config rule: the legacy config accessors.
CONFIG_ALIASES = CONFIG_READS | TABLE_READS | {"config"}


def scan_tier_b_source(text: str, rel: str, names: frozenset[str]) -> Counter:
    """The uses of alias names in module ``rel``'s source: ``(rel, scope, name) -> count``. A use is an attribute read
    or write of the name, or a ``getattr``-family call whose name folds to it."""
    tree = ast.parse(text)
    found: Counter = Counter()
    for top in tree.body:
        named = isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        scope = top.name if named else "<module>"
        for node in ast.walk(top):
            if isinstance(node, ast.Attribute) and node.attr in names:
                found[(rel, scope, node.attr)] += 1
            else:
                attribute = _attribute_call(node)
                if attribute is not None and attribute[1] in names:
                    found[(rel, scope, attribute[1])] += 1
    return found


def scan_tier_b(root: Path = PACKAGE) -> Counter:
    """Every use of a pack's alias name in the modules the audit scans, except the legacy config accessors
    (:data:`CONFIG_ALIASES`) and the spellings neutral classes share (:data:`~.neutral_audit_allowlist.TIER_B_SHARED`)."""
    names = frozenset(alias_names()) - CONFIG_ALIASES - frozenset(TIER_B_SHARED)
    found: Counter = Counter()
    for rel in neutral_modules(root):
        found.update(scan_tier_b_source((root / rel).read_text(encoding="utf-8"), rel, names))
    return found


def neutral_class_members(root: Path = PACKAGE) -> frozenset[str]:
    """The names the neutral modules' classes define: methods, class attributes and fields, and ``self.<name>``
    assignments."""
    found: set[str] = set()
    for rel in neutral_modules(root):
        for cls in ast.walk(ast.parse((root / rel).read_text(encoding="utf-8"))):
            if not isinstance(cls, ast.ClassDef):
                continue
            for item in cls.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.add(item.name)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    found.add(item.target.id)
                elif isinstance(item, ast.Assign):
                    found.update(target.id for target in item.targets if isinstance(target, ast.Name))
            for node in ast.walk(cls):
                if (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.ctx, ast.Store)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "self"
                ):
                    found.add(node.attr)
    return frozenset(found)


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


class TestTierB(unittest.TestCase):
    """Neutral code uses no pack's legacy spelling the Tier B allowlist does not list, and it lists no fixed one."""

    @classmethod
    def setUpClass(cls):
        cls.found = scan_tier_b()

    def test_no_new_use(self):
        allowed = {entry[:3]: entry[3] for entry in TIER_B_ALLOWLIST}
        new = {key: count for key, count in self.found.items() if count > allowed.get(key, 0)}
        self.assertEqual(
            new,
            {},
            "neutral code uses a pack's legacy spelling; use the neutral name, or ask the pack through a hook:\n"
            + "\n".join(f'    ("{r}", "{s}", "{n}", {c}, "<reason>"),' for (r, s, n), c in sorted(new.items())),
        )

    def test_no_stale_line(self):
        stale = {entry[:3]: entry[3] for entry in TIER_B_ALLOWLIST if self.found.get(entry[:3], 0) < entry[3]}
        self.assertEqual(stale, {}, "the Tier B allowlist only shrinks: lower or delete these lines")

    def test_lines_are_unique_sorted_and_explained(self):
        keys = [entry[:3] for entry in TIER_B_ALLOWLIST]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys, sorted(keys))
        for entry in TIER_B_ALLOWLIST:
            with self.subTest(entry=entry[:3]):
                self.assertEqual(len(entry), 5)
                self.assertGreater(entry[3], 0)
                self.assertTrue(entry[4].strip())

    def test_each_shared_spelling_is_an_alias_a_neutral_class_defines(self):
        aliases, members = alias_names(), neutral_class_members()
        for name, reason in TIER_B_SHARED.items():
            with self.subTest(name=name):
                self.assertIn(name, aliases)
                self.assertIn(name, members)
                self.assertTrue(reason.strip())

    def test_the_names_come_from_the_registered_alias_tables(self):
        names = alias_names()
        self.assertEqual(names["filing_status"], frozenset({"Person", "Family", "PaymentUnit"}))
        self.assertIn("IncomeLedger", names["add_deduction"])
        self.assertNotIn("zy_withheld", names)  # a test-only stub's table

    def test_the_scanner_finds_attribute_and_getattr_uses(self):
        found = dict(
            scan_tier_b_source(
                "def f(person, unit, ledger):\n"
                "    a = person.filing_status\n"
                "    b = unit.agi()\n"
                "    person.filing_status = None\n"
                "    c = getattr(person, 'agi_' + 'history')\n"
                "    d = person.name\n",
                "people/sample.py",
                frozenset({"filing_status", "agi", "agi_history"}),
            )
        )
        self.assertEqual(
            found,
            {
                ("people/sample.py", "f", "filing_status"): 2,
                ("people/sample.py", "f", "agi"): 1,
                ("people/sample.py", "f", "agi_history"): 1,
            },
        )


class TestScanner(unittest.TestCase):
    """The scanner finds each kind of violation and nothing else (the audit is not vacuous)."""

    CODES = frozenset({"US", "USD", "ZZ"})

    def _scan(self, text: str, rel: str = "people/sample.py") -> dict:
        return dict(scan_source(text, rel, self.CODES, packs=frozenset({"us", "zz"})))

    def test_dynamic_imports_with_a_folded_name(self):
        found = self._scan(
            "import importlib\n"
            "from importlib import import_module\n"
            "def f(name):\n"
            "    importlib.import_module('life_model.countries.us.tax')\n"
            "    import_module('.us', 'life_model.countries')\n"
            "    __import__('life_model.' + 'countries.us')\n"
            "    importlib.import_module('..countries.us.agents', __package__)\n"
            "    __import__('tax.federal', globals(), locals(), [], 2)\n"
            "    importlib.import_module(name)\n"
            "    importlib.import_module('life_model.countries.treaties')\n"
        )
        self.assertEqual(
            found,
            {
                ("people/sample.py", "f", "import", "life_model.countries.us.tax"): 1,
                ("people/sample.py", "f", "import", "life_model.countries.us"): 2,
                ("people/sample.py", "f", "import", "life_model.countries.us.agents"): 1,
                ("people/sample.py", "f", "import", "life_model.tax.federal"): 1,
            },
        )

    def test_getattr_with_a_folded_name(self):
        found = self._scan(
            "def f(countries, model, config, name):\n"
            "    a = getattr(countries, 'u' + 's')\n"
            "    b = getattr(model, 'config')\n"
            "    c = hasattr(model, 'year_' + 'config')\n"
            "    d = getattr(config, 'tax')\n"
            "    e = getattr(model.base_config, 'healthcare')\n"
            "    g = getattr(model, name)\n"
            "    h = getattr(model.financial_config, 'economy')\n"
            "    i = getattr(person, 'name')\n"
        )
        self.assertEqual(
            {key[2:]: count for key, count in found.items()},
            {
                ("import", "life_model.countries.us"): 1,
                ("config", "model.config"): 1,
                ("config", "year_config"): 1,
                ("config", "config.tax"): 1,
                ("config", "financial_config.economy"): 1,
            },
        )

    def test_folded_literals_count_once(self):
        found = self._scan(
            "def f(c, x):\n"
            "    return c == 'U' + 'S' or c == f'{\"U\"}SD' or c == 'zz'.upper() or c == x + 'US' or c == 'U' + x\n"
        )
        self.assertEqual(
            found,
            {
                ("people/sample.py", "f", "literal", "US"): 2,
                ("people/sample.py", "f", "literal", "USD"): 1,
                ("people/sample.py", "f", "literal", "ZZ"): 1,
            },
        )

    def test_a_name_assigned_the_model_reads_as_the_model(self):
        found = self._scan(
            "class A:\n"
            "    def f(self):\n"
            "        m = self.model\n"
            "        n = m\n"
            "        fc = n.financial_config\n"
            "        return m.config.economy, n.tax_year, fc.tax, fc.economy, fc.base, getattr(n, 'config')\n"
        )
        self.assertEqual(
            {key[3]: count for key, count in found.items()},
            {"model.config": 2, "tax_year": 1, "config.tax": 1, "financial_config.economy": 1},
        )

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
