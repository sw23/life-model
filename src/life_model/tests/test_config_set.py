# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The config set: the neutral base, the U.S. tree and other countries' configs."""

import tempfile
import unittest
import warnings
from pathlib import Path
from typing import Literal
from unittest import mock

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
from ..countries import (
    Country,
    UnknownCountryError,
    get_country,
    known_countries,
    register_country,
    unregister_country,
)
from ..currency import Currency
from ..model import LifeModel
from .spec_helpers import FIXTURE_CONFIG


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
            set(BaseFinancialConfigModel.model_fields),
            {"accounts", "insurance", "debt", "housing", "equity_comp", "payroll", "economy", "healthcare"},
        )
        self.assertEqual(set(BaseAccountsConfig.model_fields), {"bank", "brokerage"})
        self.assertEqual(set(BaseHousingConfig.model_fields), {"closing_cost_percent", "selling_cost_percent"})
        self.assertTrue(issubclass(AccountsConfig, BaseAccountsConfig))
        self.assertTrue(issubclass(HousingConfig, BaseHousingConfig))
        for country_only in ("tax", "retirement", "social_security", "dependents", "estate", "tax_years"):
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


class TestBaseConfig(unittest.TestCase):
    """The neutral base stands alone: reading it loads no tree, and once the U.S. tree is loaded it is the tree's."""

    def test_a_config_loads_the_us_tree_on_first_read(self):
        config = FinancialConfig()
        self.assertFalse(config.loaded)
        base = config.base
        self.assertIs(type(base), BaseFinancialConfigModel)
        self.assertIs(config.base, base)
        self.assertFalse(config.loaded)
        tree = config.model
        self.assertTrue(config.loaded)
        self.assertIs(config.base, tree)
        expected = base.model_dump()
        self.assertEqual(_restricted(tree.model_dump(), expected), expected)

    def test_a_config_file_is_read_at_once(self):
        self.assertTrue(FinancialConfig(config_file=str(FIXTURE_CONFIG)).loaded)

    def test_reset_forgets_the_loaded_tree(self):
        config = FinancialConfig()
        config.model  # noqa: B018
        config.reset_to_defaults()
        self.assertFalse(config.loaded)

    def test_a_us_default_model_loads_the_tree_at_construction(self):
        model = LifeModel(start_year=2026, end_year=2027)
        self.assertTrue(model.config.loaded)
        self.assertIs(model.base_config, model.config.model)
        self.assertIs(model.economy.config, model.config.model.economy)
        self.assertIs(model.config_set.tree_country(), get_country("US"))
        self.assertEqual(model.config_set.tree_code(), "US")

    def test_a_payment_unit_reads_its_years_tree_view(self):
        from ..people.family import Family
        from ..people.payment_unit import PaymentUnit
        from ..people.person import Person, Spending

        model = LifeModel(start_year=2026, end_year=2027)
        person = Person(Family(model), "Ann", 40, 65, Spending(model, base_annual=0))
        unit = PaymentUnit([person])
        self.assertIs(unit.config, model.config_for_year(2026))


def _restricted(tree, base):
    """The U.S. tree's data restricted to the keys of the base's (the tree's sections extend the base's)."""
    if isinstance(tree, dict) and isinstance(base, dict):
        return {key: _restricted(tree[key], value) for key, value in base.items()}
    return tree


class TestModelWithoutTheUS(unittest.TestCase):
    """A model whose default country is not the U.S. is built on the base and never asks for the U.S. year config."""

    def setUp(self):
        from .stub_countries import register_stub_countries

        register_stub_countries(self)

    def test_a_zz_household_is_built_on_the_base(self):
        from ..account.bank import BankAccount
        from ..people.family import Family
        from ..people.person import Person, Spending
        from ..work.job import Job, Salary

        with (
            mock.patch.object(USConfigModel, "load_defaults", wraps=USConfigModel.load_defaults) as loads,
            mock.patch.object(LifeModel, "config_for_year", autospec=True, side_effect=LifeModel.config_for_year) as us,
        ):
            model = LifeModel(start_year=2026, end_year=2028, seed=1, default_country="ZZ", checks="strict")
            ann = Person(Family(model), "Ann", 40, 65, Spending(model, base_annual=24_000))
            BankAccount(ann, company="ZZ Bank", balance=50_000, interest_pct=0.0)
            Job(ann, company="ZZ Local", salary=Salary(model, base_annual=60_000))
            loads.assert_not_called()
            self.assertFalse(model.config.loaded)
            self.assertIs(model.economy.config, model.base_config.economy)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model.run()
        # A ZZ household's taxes, limits and debts never ask for the U.S. year config. The run itself still loads
        # the U.S. tree: a person's monthly step reads the U.S. retirement age for its event.
        us.assert_not_called()
        self.assertEqual(model.reporting_currency, "ZZD")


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

    def test_the_set_projects_the_tree_like_any_country(self):
        config = FinancialConfig()
        configs = ConfigSet(config)
        calls = []

        def factor():
            calls.append(1)
            return 1.0

        view = configs.for_year("US", 2030, factor)
        self.assertIsInstance(view, FinancialConfig)
        self.assertEqual(view.model, config.model.for_year(2030, 1.0))
        self.assertIs(configs.for_year("US", 2030, factor), view)
        self.assertEqual(len(calls), 1)  # asked only for the year it projected
        self.assertIs(configs.country_model("US"), config.model)

    def test_a_year_config_follows_a_scenario_and_the_registry(self):
        model = LifeModel(start_year=2026, end_year=2030)
        before = model.year_config_for("ZZ", 2026)
        self.assertIs(model.year_config_for("ZZ", 2026), before)
        model.config.apply_scenario("patched", {"countries": {"ZZ": {"max_pension_by_year": {2026: 20000}}}})
        self.assertEqual(model.year_config_for("ZZ", 2026).max_pension, 20000)
        model.config.country_models = {}
        self.assertEqual(model.year_config_for("ZZ", 2026).max_pension, 10400)
        tree = model.config_for_year(2026)
        model.config.apply_scenario("tree", {"dependents": {"ctc_per_child": 2500}})
        self.assertIsNot(model.config_for_year(2026), tree)
        unregister_country("ZZ")
        try:
            with self.assertRaises(UnknownCountryError):
                model.year_config_for("ZZ", 2026)
        finally:
            register_country(STUB, test_only=True)
        self.assertEqual(model.year_config_for("ZZ", 2026).max_pension, 10400)


class TestOneTreeModel(unittest.TestCase):
    """Only one registered pack's config model may extend the neutral base: it is the tree behind ``model.config``."""

    def test_a_second_tree_model_is_refused(self):
        class SecondTree(BaseFinancialConfigModel, CountryConfigModel):
            pass

        country = Country(code="ZX", name="Treeland", currency=Currency("ZXD", "X$", 2), config_model=SecondTree)
        with self.assertRaisesRegex(ValueError, r"Treeland.*\(US\).*only one pack's config model may"):
            register_country(country, test_only=True)
        self.assertNotIn("ZX", {c.code for c in known_countries()})
        self.assertIs(ConfigSet.tree_country(), get_country("US"))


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
            "countries.US: economy.inflation patch the neutral base": {"US": {"economy": {"inflation": 1.0}}},
            "expected a mapping": {"ZZ": 5},
        }
        for message, block in cases.items():
            with self.subTest(block=block), self.assertRaisesRegex(ValueError, message):
                cfg.apply_scenario("bad", {"countries": block})
        with self.assertRaisesRegex(ValueError, "'countries' maps country codes"):
            cfg.apply_scenario("bad", {"countries": ["ZZ"]})
        self.assertIsNone(cfg.scenario)  # nothing was applied
        self.assertEqual(cfg.country_models, {})

    def test_the_us_block_is_the_equal_spelling_of_its_top_level_keys(self):
        top, block = FinancialConfig(), FinancialConfig()
        top.apply_scenario("top", {"tax": {"state": {"tax_rate": 9.0}}, "economy": {"inflation": 4.0}})
        block.apply_scenario(
            "block", {"economy": {"inflation": 4.0}, "countries": {"US": {"tax": {"state": {"tax_rate": 9.0}}}}}
        )
        self.assertEqual(block.model, top.model)
        self.assertEqual(block.country_models, {})

    def test_the_us_block_is_merged_over_the_top_level_keys(self):
        cfg = FinancialConfig()
        cfg.apply_scenario(
            "both", {"tax": {"state": {"tax_rate": 9.0}}, "countries": {"US": {"tax": {"state": {"tax_rate": 7.0}}}}}
        )
        self.assertEqual(cfg.tax.state.tax_rate, 7.0)

    def test_the_us_block_is_validated_like_the_top_level(self):
        cfg = FinancialConfig()
        with self.assertRaisesRegex(ValueError, "Invalid scenario 'bad'"):
            cfg.apply_scenario("bad", {"countries": {"US": {"tax": {"state": {"tax_rat": 9.0}}}}})
        with self.assertRaisesRegex(ValueError, "insurance.life.default_cash_value_growth_rate patch the neutral base"):
            cfg.apply_scenario(
                "bad", {"countries": {"US": {"insurance": {"life": {"default_cash_value_growth_rate": 1.0}}}}}
            )

    def test_neutral_keys_patch_the_base_without_loading_the_us_tree(self):
        cfg = FinancialConfig()
        cfg.apply_scenario(
            "stochastic", {"economy": {"mode": "stochastic"}, "debt": {"unpaid_balance_interest_rate": 9}}
        )
        self.assertFalse(cfg.loaded)
        self.assertEqual((cfg.base.economy.mode, cfg.base.debt.unpaid_balance_interest_rate), ("stochastic", 9))
        eager = FinancialConfig()
        eager.model  # noqa: B018
        eager.apply_scenario(
            "stochastic", {"economy": {"mode": "stochastic"}, "debt": {"unpaid_balance_interest_rate": 9}}
        )
        self.assertEqual(cfg.model, eager.model)  # the patch is replayed when the tree loads
        self.assertIs(cfg.base, cfg.model)
        self.assertEqual(cfg.scenario, "stochastic")

    def test_a_us_key_loads_the_tree_and_keeps_earlier_neutral_patches(self):
        cfg = FinancialConfig()
        cfg.apply_scenario("a", {"economy": {"inflation": 4.0}})
        self.assertFalse(cfg.loaded)
        cfg.apply_scenario("b", {"tax": {"state": {"tax_rate": 9.0}}})
        self.assertTrue(cfg.loaded)
        self.assertEqual((cfg.economy.inflation, cfg.tax.state.tax_rate), (4.0, 9.0))

    def test_an_invalid_neutral_patch_applies_nothing(self):
        cfg = FinancialConfig()
        with self.assertRaisesRegex(ValueError, "Invalid scenario 'bad'"):
            cfg.apply_scenario("bad", {"economy": {"inflation": "x"}})
        self.assertFalse(cfg.loaded)
        self.assertIsNone(cfg.scenario)
        self.assertEqual(cfg.economy.inflation, 3.0)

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


if __name__ == "__main__":
    unittest.main()
