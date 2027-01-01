# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Countries on equal footing: the U.S. is one country pack among others.

A household in a stub default country runs with nothing from the U.S.: no U.S. config, profile, column, currency
or wording. An interpreter without the U.S. pack imports and runs it. The generated docs label neutral things
neutrally, every capability the U.S. pack uses is one a stub pack uses too, and adding a pack needs no edit to
neutral code. Each test marked as an expected failure names what it waits for.
"""

import dataclasses
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
import warnings
from pathlib import Path
from typing import get_args
from unittest import mock

from pydantic import BaseModel

from ..api import build
from ..countries import Country, get_country, is_test_only, known_countries
from ..frame_columns import NEUTRAL_COLUMNS, column_country
from ..invariants import check_model
from ..spec import schema as s
from ..spec import validate_spec
from ..tools import supported_tools
from .stub_countries import register_stub_countries, zy_country, zz_country
from .test_neutral_audit import is_pack_module

REPO = Path(__file__).resolve().parents[3]

#: The tools that support every country.
EVERY_COUNTRY_TOOLS = frozenset({"run", "explain", "compare", "montecarlo", "validate"})


def household(country: str | None = None) -> dict:
    """Two people with a job and a bank each, a child, a rental, a marriage in 2027, a move in 2031 that ends the
    rental and buys a home with a mortgage, and the home's sale in 2034, 2026-2035. With ``country``, every residence
    and the default country name it; without, nothing names a country or a currency."""

    def person(pid: str, name: str, birth: str, salary: float, balance: float) -> dict:
        entry = {
            "id": pid,
            "name": name,
            "age": 2025 - int(birth[:4]),
            "birth": birth,
            "retirement_age": 65,
            "spending": {"amount_annual": 30000, "growth_pct": "economy"},
            "jobs": [{"id": f"{pid}_job", "company": "Co", "salary_annual": salary, "raise_pct": "economy"}],
            "accounts": [{"kind": "bank", "balance": balance}],
        }
        if country:
            entry["residency"] = [{"country": country}]
        return entry

    alex = person("alex", "Alex", "1990-03", 90000, 60000)
    alex["children"] = [{"id": "kim", "name": "Kim", "birth_year": 2022, "cost_override_annual": 6000}]
    alex["housing"] = [{"kind": "rental", "id": "flat", "rent_monthly": 1500, "rent_growth_pct": 2}]
    home = {
        "kind": "home",
        "id": "house",
        "purchase_price": 300000,
        "mortgage": {"original_amount": 240000, "rate_pct": 5.0, "term_years": 30},
        "value_growth_pct": 2,
        "expenses": {"property_tax_pct": 1.0, "insurance_pct": 0.5},
    }
    data = {
        "meta": {
            "name": "two earners",
            "start_year": 2026,
            "end_year": 2035,
            "accepted_warnings": ["unmarried_adults", "cash_not_invested", "no_property_rules"],
        },
        "people": [alex, person("sam", "Sam", "1991-07", 60000, 20000)],
        "events": [
            {"action": "marry", "person": "alex", "spouse": "sam", "at": {"year": 2027, "month": 6}},
            {"action": "end_rental", "person": "alex", "at": {"year": 2031}, "rental": "flat"},
            {"action": "buy_home", "person": "alex", "at": {"year": 2031}, "home": home, "down_payment": 60000},
            {"action": "sell_home", "person": "alex", "at": {"year": 2034}, "home": "house"},
        ],
    }
    if country:
        data["meta"]["default_country"] = country
    return data


def _build(data: dict):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build(s.HouseholdSpec.model_validate(data), seed=1, checks="strict")


class TestStubDefaultCountry(unittest.TestCase):
    """A household in the stub country ZZ, with ZZ the default country."""

    def setUp(self):
        register_stub_countries(self, fragments=True)

    def test_the_household_runs_with_zz_named(self):
        model = _build(household("ZZ"))
        result = model.run()
        self.assertEqual(model.reporting_currency, "ZZD")
        self.assertEqual(result.years, list(range(2026, 2036)))
        self.assertFalse(result.monthly_balance_sheets.empty)
        self.assertEqual(check_model(model), [])

    def test_a_stub_default_country_needs_nothing_from_the_us(self):
        from ..config.financial_config import FinancialConfig
        from ..countries import default_country_as
        from ..countries.us.config import USConfigModel
        from ..model import LifeModel

        data = household()
        with (
            default_country_as("ZZ"),
            # A config of its own for the validator, so a read of the U.S. tree loads it here whatever earlier tests
            # loaded into the shared default.
            mock.patch("life_model.spec.validate.default_financial_config", side_effect=FinancialConfig),
            mock.patch.object(USConfigModel, "load_defaults", wraps=USConfigModel.load_defaults) as loads,
            mock.patch.object(
                LifeModel, "config_for_year", autospec=True, side_effect=LifeModel.config_for_year
            ) as year_config,
        ):
            spec = s.HouseholdSpec.model_validate(data)
            findings = validate_spec(spec)
            self.assertEqual([f for f in findings if f.level == "error"], [])
            # A bare dollar sign: a stub currency's own symbol (Z$) is allowed.
            us_words = re.compile(
                r"(?<![A-Z])\$|\bUSD?\b|dollars|federal|\bAGI\b|\bIRS\b|Medicare|Social Security|SINGLE"
            )
            self.assertEqual([f.message for f in findings if us_words.search(f.message)], [])
            model = _build(data)
            result = model.run()
            self.assertEqual(model.reporting_currency, "ZZD")
            self.assertEqual(check_model(model), [])
            texts = {f"explain {year}": result.explain(year) for year in result.years}
            with tempfile.TemporaryDirectory() as directory:
                texts["result.json"] = result.to_json(Path(directory) / "result.json").read_text(encoding="utf-8")
                for path in sorted(result.to_csv(Path(directory) / "csv").glob("*.csv")):
                    texts[path.name] = path.read_text(encoding="utf-8")
            # Collected rather than checked in subtests, whose failures an expected failure does not absorb.
            us_named = [name for name, text in texts.items() if re.search(r"\bUSD?\b", text)]
            us_worded = [
                name
                for name, text in texts.items()
                if name.startswith("explain") and re.search(r"(?i)(?<![a-z])\$|dollars|federal|\bAGI\b|\bIRS\b", text)
            ]
            dollar_events = [m for m in result.events["message"].astype(str) if re.search(r"(?<![A-Z])\$", m)]
            self.assertEqual((us_named, us_worded, dollar_events), ([], [], []))
            loads.assert_not_called()
            year_config.assert_not_called()
            for person in model.household.people.values():
                self.assertNotIn("US", {**person._profiles, **person._unconnected_profiles})
            columns = list(result.model_frame.columns)
            self.assertTrue({c.title for c in NEUTRAL_COLUMNS} <= set(columns))
            self.assertEqual([c for c in columns if column_country(c) == "US"], [])
            declared = get_country("ZZ").supported_tools or frozenset()
            self.assertEqual(supported_tools(model), EVERY_COUNTRY_TOOLS | declared)


_WITHOUT_US = """
import json, re, sys, types, unittest
sys.modules["life_model.countries.us"] = types.ModuleType("life_model.countries.us")
import life_model
from life_model.countries import default_country_as, known_countries
from life_model.tests.stub_countries import register_stub_countries
case = unittest.TestCase()
register_stub_countries(case, fragments=True)
with default_country_as("ZZ"):
    result = life_model.run(json.loads(sys.argv[1]), seed=1, checks="strict")
unit = re.search("All amounts in nominal ([A-Za-z]+)[.]", result.explain(result.years[0])).group(1)
print(json.dumps([[c.code for c in known_countries()], unit, result.years[-1]]))
case.doCleanups()
"""


class TestWithoutTheUSPack(unittest.TestCase):
    def test_an_interpreter_without_the_us_pack_runs_the_household(self):
        # The package under test, with its tests, which an installed wheel leaves out.
        env = dict(os.environ)
        package_root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [package_root, env.get("PYTHONPATH")]))
        done = subprocess.run(
            [sys.executable, "-c", _WITHOUT_US, json.dumps(household())],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            env=env,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        countries, currency, last_year = json.loads(done.stdout.splitlines()[-1])
        self.assertNotIn("US", countries)
        self.assertEqual((currency, last_year), ("ZZD", 2035))


def _rows(text: str) -> list[list[str]]:
    """The cells of each Markdown table row in ``text`` (escaped pipes stay inside their cell)."""
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not line.startswith("|---") and not line.startswith("| ---"):
            rows.append([cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]])
    return rows


def _sections(text: str) -> dict[str, str]:
    """``text``'s level-two sections by heading."""
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


class TestGeneratedDocs(unittest.TestCase):
    """The generated references label neutral fields, constructors and columns without a country."""

    def test_the_spec_reference_shows_no_currency_on_a_neutral_field(self):
        from ..spec import fragments
        from ..spec.docs import render_markdown

        owned, legacy_rows = set(), set()
        for fragment in fragments.fragments():
            models, rows = _owned(fragment)
            owned |= models
            legacy_rows |= rows
        neutral = _models(s.HouseholdSpec, stop=owned)
        currencies = {c.currency.code for c in known_countries()}
        sections = _sections(render_markdown())
        labeled = []
        for model in sorted(neutral, key=lambda m: m.__name__):
            for row in _rows(sections.get(model.__name__, ""))[1:]:
                name = row[0].strip("`")
                if row[2].partition("/")[0] in currencies and (model, name) not in legacy_rows:
                    labeled.append(f"{model.__name__}.{name}: {row[2]}")
        self.assertEqual(labeled, [])

    def test_the_cheat_sheet_shows_no_dollars_on_a_neutral_constructor(self):
        text = (REPO / "docs" / "constructor-cheatsheet.md").read_text(encoding="utf-8")
        sections = _sections(text)
        modules = {}
        for row in _rows(sections["Core constructors"])[1:]:
            found = re.match(r"`(\w+)` \(([\w.]+)\)", row[0])
            if found:
                modules[found[1]] = found[2]
        dollars = []
        for row in _rows(sections["Silent defaults"])[1:]:
            name = re.match(r"`(\w+)\(", row[0])
            module = modules.get(name[1]) if name else None
            if module and not is_pack_module(module) and "$" in " ".join(row):
                dollars.append(name[1])
        self.assertTrue(modules)
        self.assertEqual(dollars, [])

    def test_the_outputs_glossary_marks_no_core_column_with_a_country(self):
        text = (REPO / "docs" / "outputs.md").read_text(encoding="utf-8")
        rows = _rows(_sections(text)["Model frame (one row per year)"])
        header, *rows = rows
        column_set, country = header.index("Set"), header.index("Country")
        marked = [row[0] for row in rows if len(row) == len(header) and row[column_set] and row[country]]
        self.assertTrue(rows)
        self.assertEqual(marked, [])


def _models(annotation, stop=frozenset()) -> set:
    """The spec models reachable from ``annotation`` through field annotations, not entering a model in ``stop``."""
    found = set()

    def visit(annotation):
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if annotation not in found and annotation not in stop:
                found.add(annotation)
                for info in annotation.model_fields.values():
                    visit(info.annotation)
            return
        for arg in get_args(annotation):
            visit(arg)

    visit(annotation)
    return found


def _direct(annotation) -> list:
    """The spec models ``annotation`` names (``list[Person]`` -> ``[Person]``), not their fields' models."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [model for arg in get_args(annotation) for model in _direct(arg)]


def _owned(fragment) -> tuple[set, set]:
    """The spec models a country's fragment owns (the models it registers and those under its legacy fields), and its
    legacy fields as ``(model, field name)``."""
    if fragment.country is None:
        return set(), set()
    registered = [*fragment.public_pensions, *fragment.elections, *fragment.events, *fragment.accounts]
    models = {model for model in [*registered, *fragment.item_blocks.values()] if model is not None}
    for document in fragment.documents:  # with the models only it uses (a state return)
        models |= _models(document)
    rows = set()
    for path in fragment.legacy_fields:
        *parents, name = path.replace("[]", "").split(".")
        model = s.HouseholdSpec
        for parent, child in zip(parents, [*parents, name][1:], strict=True):
            (model,) = (m for m in _direct(model.model_fields[parent].annotation) if child in m.model_fields)
        rows.add((model, name))
        models |= _models(model.model_fields[name].annotation)
    return models, rows


class TestCapabilityParity(unittest.TestCase):
    """Every ``Country`` slot and ``TaxSystem`` hook the U.S. pack fills, a stub pack fills too."""

    def test_every_capability_the_us_uses_a_stub_uses(self):
        from ..tax_system import TaxSystem, TaxSystemDefaults

        us, stubs = get_country("US"), (zz_country(), zy_country())
        identity = {"code", "name", "currency", "order", "simulated"}
        legacy = {"aliases", "legacy_return_keys", "frame_replaces_neutral"}
        missing = []
        for field in dataclasses.fields(Country):
            if field.name in identity | legacy:
                continue
            if field.default_factory is not dataclasses.MISSING:
                default = field.default_factory()
            else:
                default = field.default
            if getattr(us, field.name) != default and all(getattr(stub, field.name) == default for stub in stubs):
                missing.append(field.name)

        def fills(system, hook):
            own = getattr(type(system), hook, None)
            return own is not None and own is not getattr(TaxSystemDefaults, hook, None)

        for hook in sorted(TaxSystem.__protocol_attrs__):
            if fills(us.tax_system, hook) and not any(fills(stub.tax_system, hook) for stub in stubs):
                missing.append(f"TaxSystem.{hook}")
        self.assertEqual(missing, [])


class TestAddingACountry(unittest.TestCase):
    """A new pack is picked up with no edit outside its directory."""

    def test_packs_are_discovered_and_shipped_by_pattern(self):
        from .. import countries

        packs = tuple(c for c in known_countries() if not is_test_only(c.code))
        self.assertEqual(countries.discover_countries(), packs)
        package_data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"][
            "package-data"
        ]
        self.assertIn("*/data/*.yaml", package_data["life_model.countries"])
        for path in ("pyproject.toml", "docs/Makefile", "scripts/generate_country_status.py"):
            text = (REPO / path).read_text(encoding="utf-8")
            for pack in packs:
                self.assertIsNone(re.search(rf"countries[/.]{pack.code.lower()}\b", text), path)


if __name__ == "__main__":
    unittest.main()
