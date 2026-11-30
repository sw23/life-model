# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The config set: the neutral base, the U.S. tree and other countries' configs."""

import ast
import re
import tempfile
import unittest
from pathlib import Path
from typing import Literal

import yaml

from ..config.config_set import ConfigSet, MissingCountryConfigError
from ..config.financial_config import FinancialConfig
from ..config.models import (
    AccountsConfig,
    BaseAccountsConfig,
    BaseFinancialConfigModel,
    BaseHousingConfig,
    CountryConfigModel,
    FinancialConfigModel,
    HousingConfig,
    USConfigModel,
)
from ..config.scenarios import set_scenario_directory
from ..countries import Country, UnknownCountryError, get_country, register_country, unregister_country
from ..currency import Currency
from ..model import LifeModel
from .spec_helpers import FIXTURE_CONFIG

PACKAGE = Path(__file__).resolve().parents[1]


class StubConfigModel(CountryConfigModel):
    """A test country's config: a year table of maximum pensions, rounded to the nearest 10."""

    data_package = "life_model.tests.fixtures.stub_country"

    pension_age: int
    max_pension_by_year: dict[int, int]
    projection: Literal["indexed", "frozen"] = "indexed"
    #: The year's maximum pension (set by :meth:`for_year`).
    max_pension: int | None = None

    def published_years(self) -> tuple[int, ...]:
        return tuple(sorted(self.max_pension_by_year))

    def indexes_unpublished_years(self) -> bool:
        return self.projection == "indexed"

    def for_year(self, year, inflation_factor=1.0):
        published = self.published_years()
        chosen = max([y for y in published if y <= year] or published[:1])
        amount = round(self.max_pension_by_year[chosen] * inflation_factor / 10) * 10
        return self.model_copy(update={"max_pension": amount})


#: A stub country with a config model; :data:`NO_CONFIG` has none.
STUB = Country(code="ZZ", name="Stubland", currency=Currency("ZZD", "Z$", 2), config_model=StubConfigModel)
NO_CONFIG = Country(code="ZY", name="Plainland", currency=Currency("ZYD", "Y$", 2))


class StubCountryCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for country in (STUB, NO_CONFIG):
            register_country(country, test_only=True)
            cls.addClassCleanup(unregister_country, country.code)


class TestConfigModels(unittest.TestCase):
    def test_us_tree_extends_the_base_and_keeps_its_name(self):
        self.assertIs(FinancialConfigModel, USConfigModel)
        self.assertTrue(issubclass(USConfigModel, BaseFinancialConfigModel))
        self.assertTrue(issubclass(USConfigModel, CountryConfigModel))
        self.assertIs(get_country("US").config_model, USConfigModel)
        self.assertIs(type(FinancialConfig().model), USConfigModel)

    def test_base_holds_only_the_neutral_sections(self):
        self.assertEqual(
            set(BaseFinancialConfigModel.model_fields), {"accounts", "debt", "housing", "economy", "payroll"}
        )
        self.assertEqual(set(BaseAccountsConfig.model_fields), {"bank", "brokerage"})
        self.assertEqual(set(BaseHousingConfig.model_fields), {"closing_cost_percent", "selling_cost_percent"})
        self.assertTrue(issubclass(AccountsConfig, BaseAccountsConfig))
        self.assertTrue(issubclass(HousingConfig, BaseHousingConfig))
        for country_only in ("tax", "retirement", "social_security", "healthcare", "tax_years"):
            self.assertNotIn(country_only, BaseFinancialConfigModel.model_fields)

    def test_us_tree_has_every_section(self):
        self.assertEqual(
            set(USConfigModel.model_fields),
            {
                "tax",
                "retirement",
                "social_security",
                "accounts",
                "insurance",
                "debt",
                "housing",
                "estate",
                "economy",
                "healthcare",
                "dependents",
                "equity_comp",
                "payroll",
                "tax_years",
                "tax_years_projection",
            },
        )
        self.assertIs(USConfigModel.model_fields["accounts"].annotation, AccountsConfig)
        self.assertIs(USConfigModel.model_fields["housing"].annotation, HousingConfig)

    def test_us_load_defaults_is_the_packaged_tree(self):
        self.assertEqual(USConfigModel.load_defaults(), FinancialConfig().model)

    def test_frozen_fixture_loads_unchanged(self):
        raw = yaml.safe_load(FIXTURE_CONFIG.read_text(encoding="utf-8"))
        config = FinancialConfig(config_file=str(FIXTURE_CONFIG))
        self.assertIs(type(config.model), USConfigModel)
        self.assertEqual(config.model, USConfigModel(**raw))
        self.assertEqual(config.model.tax_years_projection, "frozen")

    def test_year_projection_lives_on_the_us_tree(self):
        config = FinancialConfig()
        last = max(config.model.tax_years)
        self.assertEqual(config.tax_year(last + 5, 1.2), config.model.tax_year(last + 5, inflation_factor=1.2))
        view = config.year_view(config.tax_year(last + 5, 1.2), 1.2)
        self.assertEqual(view.model, config.model.for_year(last + 5, 1.2))
        self.assertEqual(config.model.published_years(), tuple(sorted(config.model.tax_years)))
        self.assertTrue(config.model.indexes_unpublished_years())
        self.assertFalse(FinancialConfig(config_file=str(FIXTURE_CONFIG)).model.indexes_unpublished_years())

    def test_a_country_model_without_a_table_is_its_own_year(self):
        class Flat(CountryConfigModel):
            rate: float = 1.0

        flat = Flat.load_defaults()
        self.assertEqual(flat.published_years(), ())
        self.assertFalse(flat.indexes_unpublished_years())
        self.assertIs(flat.for_year(2040, 1.5), flat)


class TestUSOnlyModel(unittest.TestCase):
    def test_construction_builds_no_config_set(self):
        model = LifeModel(start_year=2026, end_year=2027)
        self.assertIsNone(model._config_set)
        self.assertEqual(model.config.country_models, {})
        self.assertIs(type(model.config.model), USConfigModel)

    def test_us_config_is_model_config(self):
        model = LifeModel(start_year=2026, end_year=2027)
        self.assertIs(model.country_config("US"), model.config)
        self.assertIs(model.config_set.base, model.config.model)
        self.assertIs(model.config_set.country("US"), model.config)
        for year in (2026, 2040):
            self.assertIs(model.year_config_for("US", year), model.config_for_year(year))

    def test_config_set_follows_a_replaced_config(self):
        model = LifeModel(start_year=2026, end_year=2027)
        first = model.config_set
        self.assertIs(model.config_set, first)
        model.config = FinancialConfig(config_file=str(FIXTURE_CONFIG))
        self.assertIs(model.config_set.us, model.config)

    def test_unknown_country(self):
        model = LifeModel(start_year=2026, end_year=2027)
        with self.assertRaises(UnknownCountryError):
            model.country_config("QQ")


class TestCountryConfigs(StubCountryCase):
    def test_defaults_load_from_the_packs_data_files_in_name_order(self):
        model = LifeModel(start_year=2026, end_year=2030)
        config = model.country_config("ZZ")
        self.assertIsInstance(config, StubConfigModel)
        self.assertEqual(config.pension_age, 67)  # 20_patch.yaml overrides 10_pension.yaml
        self.assertEqual(config.max_pension_by_year, {2025: 10000, 2026: 10400, 2027: 10800})
        self.assertIs(model.country_config("ZZ"), config)  # loaded once

    def test_a_country_without_a_config_model(self):
        model = LifeModel(start_year=2026, end_year=2027)
        with self.assertRaisesRegex(MissingCountryConfigError, "Plainland"):
            model.country_config("ZY")

    def test_published_years_are_the_table(self):
        model = LifeModel(start_year=2026, end_year=2030)
        self.assertEqual(model.year_config_for("ZZ", 2026).max_pension, 10400)
        self.assertEqual(model.year_config_for("ZZ", 2024).max_pension, 10000)  # before the table: earliest

    @staticmethod
    def _with_zzd_economy(**block) -> LifeModel:
        """A model whose economy has ZZD series (``block`` patches them), so ZZ can index its table."""
        cfg = FinancialConfig()
        cfg.apply_scenario("zzd", {"economy": {"currencies": {"ZZD": block}}})
        return LifeModel(start_year=2026, end_year=2035, config=cfg)

    def test_unpublished_years_are_indexed_by_the_countrys_inflation_and_rounding(self):
        model = self._with_zzd_economy()
        factor = 1.0
        for year in range(2027, 2031):
            factor *= 1 + model.economy.inflation(year, currency="ZZD") / 100
        projected = model.year_config_for("ZZ", 2031)
        self.assertEqual(projected.max_pension, round(10800 * factor / 10) * 10)
        self.assertEqual(projected.max_pension % 10, 0)
        self.assertIs(model.year_config_for("ZZ", 2031), projected)  # cached

    def test_the_projection_uses_the_countrys_own_cpi(self):
        model = self._with_zzd_economy(inflation=1.0)  # the reporting (USD) CPI stays 3%
        self.assertEqual(model.year_config_for("ZZ", 2031).max_pension, round(10800 * 1.01**4 / 10) * 10)

    def test_a_projection_needs_the_currencys_economy(self):
        model = LifeModel(start_year=2026, end_year=2035)
        self.assertEqual(model.year_config_for("ZZ", 2027).max_pension, 10800)  # published: no CPI needed
        with self.assertRaisesRegex(ValueError, "economy.currencies.ZZD"):
            model.year_config_for("ZZ", 2031)

    def test_a_frozen_projection(self):
        cfg = FinancialConfig()
        cfg.apply_scenario("frozen", {"countries": {"ZZ": {"projection": "frozen"}}})
        model = LifeModel(start_year=2026, end_year=2035, config=cfg)
        self.assertEqual(model.year_config_for("ZZ", 2034).max_pension, 10800)

    def test_us_year_config_is_unchanged_by_other_countries(self):
        model = self._with_zzd_economy()
        before = model.config_for_year(2033)
        model.year_config_for("ZZ", 2033)
        self.assertIs(model.year_config_for("US", 2033), before)

    def test_the_set_refuses_a_us_year_projection(self):
        configs = ConfigSet(FinancialConfig())
        with self.assertRaises(TypeError):
            configs.year_config("US", 2030, 1.0)


class TestCountriesScenarioBlock(StubCountryCase):
    def test_a_block_patches_that_country_only(self):
        cfg = FinancialConfig()
        before = cfg.model.model_dump()
        cfg.apply_scenario("zz", {"countries": {"ZZ": {"pension_age": 70, "max_pension_by_year": {2028: 11000}}}})
        self.assertEqual(cfg.model.model_dump(), before)  # the U.S. tree and the base are untouched
        self.assertEqual(cfg.scenario, "zz")
        patched = LifeModel(start_year=2026, end_year=2030, config=cfg).country_config("ZZ")
        self.assertEqual(patched.pension_age, 70)
        self.assertEqual(patched.max_pension_by_year[2028], 11000)
        self.assertEqual(patched.max_pension_by_year[2025], 10000)  # merged into the pack's defaults

    def test_top_level_keys_still_patch_the_us_tree(self):
        cfg = FinancialConfig()
        cfg.apply_scenario("both", {"economy": {"inflation": 5.0}, "countries": {"ZZ": {"pension_age": 60}}})
        self.assertEqual(cfg.economy.inflation, 5.0)
        self.assertEqual(cfg.country_models["ZZ"].pension_age, 60)

    def test_blocks_accumulate_and_reset(self):
        cfg = FinancialConfig()
        cfg.apply_scenario("a", {"countries": {"ZZ": {"pension_age": 60}}})
        cfg.apply_scenario("b", {"countries": {"ZZ": {"projection": "frozen"}}})
        self.assertEqual((cfg.country_models["ZZ"].pension_age, cfg.country_models["ZZ"].projection), (60, "frozen"))
        cfg.reset_to_defaults()
        self.assertEqual(cfg.country_models, {})

    def test_a_scenario_applied_later_reaches_the_model(self):
        cfg = FinancialConfig()
        model = LifeModel(start_year=2026, end_year=2030, config=cfg)
        self.assertEqual(model.country_config("ZZ").pension_age, 67)
        cfg.apply_scenario("later", {"countries": {"ZZ": {"pension_age": 62}}})
        self.assertEqual(model.country_config("ZZ").pension_age, 62)

    def test_year_views_carry_the_country_blocks(self):
        cfg = FinancialConfig()
        cfg.apply_scenario("zz", {"countries": {"ZZ": {"pension_age": 60}}})
        view = cfg.year_view(cfg.tax_year(2026))
        self.assertIs(view.country_models, cfg.country_models)

    def test_each_block_is_validated_against_its_countrys_model(self):
        cfg = FinancialConfig()
        cases = {
            "countries.ZZ": {"ZZ": {"pension_agee": 60}},
            "countries.QQ": {"QQ": {}},
            "Plainland has no config": {"ZY": {}},
            "top-level keys patch the United States config": {"US": {"economy": {"inflation": 1.0}}},
            "expected a mapping": {"ZZ": 5},
        }
        for message, block in cases.items():
            with self.subTest(block=block), self.assertRaisesRegex(ValueError, message):
                cfg.apply_scenario("bad", {"countries": block})
        with self.assertRaisesRegex(ValueError, "'countries' maps country codes"):
            cfg.apply_scenario("bad", {"countries": ["ZZ"]})
        self.assertIsNone(cfg.scenario)  # nothing was applied
        self.assertEqual(cfg.country_models, {})

    def test_an_invalid_block_applies_nothing(self):
        cfg = FinancialConfig()
        with self.assertRaises(ValueError):
            cfg.apply_scenario("bad", {"economy": {"inflation": 9.0}, "countries": {"ZZ": {"pension_age": "x"}}})
        self.assertEqual(cfg.economy.inflation, 3.0)

    def test_a_scenario_file_with_a_countries_block(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "zz_reform.yaml").write_text(
                "economy:\n  inflation: 4.0\ncountries:\n  ZZ:\n    pension_age: 63\n", encoding="utf-8"
            )
            set_scenario_directory(directory)
            self.addCleanup(set_scenario_directory, None)
            model = LifeModel(start_year=2026, end_year=2030, scenario="zz_reform")
        self.assertEqual(model.config.economy.inflation, 4.0)
        self.assertEqual(model.country_config("ZZ").pension_age, 63)


class TestNeutralModuleAudit(unittest.TestCase):
    """Neutral modules read only the base config, never a country-only section.

    A module belongs here once it reads only the base config. An entry is a module path relative to
    the package, or ``path::function`` for the neutral functions of a mixed module.
    """

    NEUTRAL = (
        "account/bank.py",
        "account/brokerage.py",
        "account/registered.py",
        "account/rules.py",
        "account/classes.py",
        "checks.py",
        "countries/treaties/__init__.py",
        "cross_border/__init__.py",
        "cross_border/accounts.py",
        "cross_border/fx_rules.py",
        "cross_border/income.py",
        "cross_border/moves.py",
        "cross_border/relief.py",
        "cross_border/withholding.py",
        "currency.py",
        "death.py",
        "debt/__init__.py",
        "debt/bridge.py",
        "debt/car_loan.py",
        "debt/credit_card.py",
        "debt/heloc.py",
        "debt/terms.py",
        "economy.py",
        "frame_columns.py",
        "fx.py",
        "health_system.py",
        "healthcare/public_coverage.py",
        "insurance/public_pension.py",
        "invariants.py::conservation",
        "invariants.py::monthly_conservation",
        "invariants.py::continuity",
        "invariants.py::no_negative_balances",
        "invariants.py::payroll_maximums",
        "jurisdiction.py",
        "ledger.py",
        "mortality_table.py",
        "people/country_profile.py",
        "people/payment_unit.py",
        "property_rules.py",
        "public_pension.py",
        "results.py",
        "tax_coordinator.py",
        "tax_system.py",
        "tools.py",
    )

    #: Modules that still read the U.S. view of the config (``model.config``, which stays the U.S. view) but import no
    #: country pack: the model and the person (moves, deaths, the waterfall's draws).
    NO_PACK_IMPORTS = ("model.py", "people/person.py")

    #: ``config.tax``, ``year_config.retirement``, ``config_for_year(y).social_security``, the year table.
    COUNTRY_ONLY = re.compile(
        r"config\w*(?:\([^)]*\))?\.(?:tax|social_security|retirement|healthcare)\b"
        r"|\btax_years\b|\btax_params_for_year\b|\.tax_year\("
    )

    @staticmethod
    def _source(entry: str) -> str:
        path, _, function = entry.partition("::")
        text = (PACKAGE / path).read_text(encoding="utf-8")
        if not function:
            return text
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef) and node.name == function:
                return ast.get_source_segment(text, node) or ""
        raise AssertionError(f"{entry}: no function {function!r}")

    def test_neutral_modules_read_no_country_only_config(self):
        readers = {}
        for entry in self.NEUTRAL:
            hits = self.COUNTRY_ONLY.findall(self._source(entry))
            if hits:
                readers[entry] = hits
        self.assertEqual(readers, {})

    def test_neutral_modules_import_no_country_pack(self):
        """A neutral module reaches a country only through the registry (``countries``), never its pack."""
        importers = {}
        for entry in self.NEUTRAL + self.NO_PACK_IMPORTS:
            path = entry.partition("::")[0]
            for node in ast.walk(ast.parse((PACKAGE / path).read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""] if node.level == 0 else [("." * node.level) + (node.module or "")]
                    names += [f"{names[0]}.{alias.name}" for alias in node.names]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    if re.search(r"(^|\.)countries\.(?!treaties\b)[a-z]{2}\b", name):
                        importers.setdefault(entry, []).append(name)
        self.assertEqual(importers, {})
        self.assertRegex("..countries.us.filing_unit", r"(^|\.)countries\.(?!treaties\b)[a-z]{2}\b")

    def test_audit_is_not_vacuous(self):
        for entry, sample in (
            ("countries/us/payroll.py::payroll_checks", "model.config_for_year(year).tax.fica"),
            ("invariants.py::contribution_limits", "tax_params_for_year"),
            ("housing/home.py", "year_config.tax.federal"),
        ):
            with self.subTest(entry=entry):
                self.assertIn(sample, self._source(entry))
                self.assertTrue(self.COUNTRY_ONLY.search(self._source(entry)))
        for sample in ("model.config.social_security.x", "fin.config_for_year(y).retirement", "cfg.tax_years"):
            self.assertRegex(sample, self.COUNTRY_ONLY)
        for sample in ("model.config.economy", "config.debt.credit_card", "taxes_paid"):
            self.assertNotRegex(sample, self.COUNTRY_ONLY)


if __name__ == "__main__":
    unittest.main()
