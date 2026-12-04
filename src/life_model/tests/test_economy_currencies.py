# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Per-currency economy series, the FX service, the RNG rule and ``real_terms``."""

import math
import unittest
import warnings
from unittest import mock

from pydantic import ValidationError

from .. import fx as fx_module
from ..backtest import default_realized_currency, realized_series, realized_series_by_currency
from ..config.financial_config import FinancialConfig
from ..config.models import EconomyConfig, FxConfig, FxPairConfig
from ..currency import Currency, UnknownCurrencyError, register_currency, unregister_currency
from ..economy import RATE_NAMES, MissingCurrencyEconomyError, annual_to_monthly
from ..fx import MissingFxPairError
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending

ZZD = Currency("ZZD", "Z$", 2)


def _config(**economy) -> FinancialConfig:
    cfg = FinancialConfig()
    cfg.apply_scenario("test", {"economy": economy})
    return cfg


def _model(seed=None, **economy) -> LifeModel:
    return LifeModel(start_year=2026, end_year=2035, seed=seed, config=_config(**economy))


class StubCurrencyCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        register_currency(ZZD, test_only=True)
        cls.addClassCleanup(unregister_currency, "ZZD")


class TestCurrencyConfig(unittest.TestCase):
    def test_defaults_add_no_currency_or_pair(self):
        economy = FinancialConfig().economy
        self.assertEqual(economy.currencies, {})
        self.assertEqual(economy.fx.pairs, {})
        self.assertEqual(economy.fx.cost_pct, 0.0)

    def test_a_currency_block_has_the_top_level_series(self):
        economy = EconomyConfig(
            currencies={"CAD": {"mode": "path", "inflation": 2.0, "paths": {"inflation": {"2027-3": 1}}}}
        )
        block = economy.currencies["CAD"]
        self.assertEqual(block.inflation, 2.0)
        self.assertEqual(block.paths, {"inflation": {"2027-03": 1}})
        self.assertEqual(block.stochastic.equity_vol, 15.0)
        with self.assertRaises(ValidationError):
            EconomyConfig(currencies={"CAD": {"currencies": {}}})  # no nesting
        with self.assertRaises(ValidationError):
            EconomyConfig(currencies={"cad": {}})

    def test_pair_keys_and_parameters_are_checked(self):
        self.assertEqual(FxConfig(pairs={"USD/CAD": {"rate": 1.37}}).pairs["USD/CAD"].mode, "fixed")
        for pairs in (
            {"USDCAD": {"rate": 1.37}},
            {"usd/cad": {"rate": 1.37}},
            {"USD/USD": {"rate": 1.0}},
            {"USD/CAD": {"rate": 1.37}, "CAD/USD": {"rate": 0.73}},
            {"USD/CAD": {"rate": 0.0}},
            {"USD/CAD": {}},
            {"USD/CAD": {"rate": 1.37, "mode": "drift"}},
        ):
            with self.subTest(pairs=pairs), self.assertRaises(ValidationError):
                FxConfig(pairs=pairs)
        with self.assertRaises(ValidationError):
            FxPairConfig(rate=1.0, equity_correlation={"USD": 0.8, "CAD": 0.8})
        with self.assertRaises(ValidationError):
            FxPairConfig(rate=1.0, paths={2027: -1.0})
        with self.assertRaises(ValidationError):
            FxConfig(cost_pct=-1)

    def test_a_scenario_reaches_the_new_keys(self):
        cfg = _config(currencies={"CAD": {"inflation": 2.5}}, fx={"cost_pct": 1.5, "pairs": {"USD/CAD": {"rate": 1.4}}})
        self.assertEqual(cfg.economy.currencies["CAD"].inflation, 2.5)
        self.assertEqual(cfg.economy.fx.cost_pct, 1.5)
        self.assertEqual(cfg.economy.fx.pairs["USD/CAD"].rate, 1.4)


class TestCurrencyAccessors(StubCurrencyCase):
    def test_the_reporting_currency_is_the_default_and_the_top_level(self):
        model = _model(inflation=2.5)
        economy = model.economy
        for name in RATE_NAMES:
            self.assertEqual(economy.rate(name, 2027, currency="USD"), economy.rate(name, 2027))
            self.assertEqual(economy.monthly_rates(name, 2027, currency="USD"), economy.monthly_rates(name, 2027))
        self.assertEqual(economy.inflation(currency="USD"), 2.5)
        self.assertEqual(economy.cumulative_inflation(2030, 4, currency="USD"), economy.cumulative_inflation(2030, 4))

    def test_another_currency_reads_its_block(self):
        model = _model(inflation=3.0, currencies={"ZZD": {"inflation": 2.0, "equity_return": 9.0, "cash_yield": 1.0}})
        economy = model.economy
        self.assertEqual(economy.inflation(2027, currency="ZZD"), 2.0)
        self.assertEqual(economy.equity_return(currency="ZZD"), 9.0)
        self.assertEqual(economy.cash_yield(2030, currency="ZZD"), 1.0)
        self.assertEqual(economy.wage_growth(currency="ZZD"), 3.0)  # the block's own default
        self.assertEqual(economy.bond_return(currency="ZZD"), 3.0)
        self.assertEqual(economy.home_appreciation(currency="ZZD"), 4.0)
        self.assertAlmostEqual(economy.monthly_rate("equity_return", 2027, 3, currency="ZZD"), annual_to_monthly(9.0))
        self.assertEqual(economy.rate("inflation", 2027, currency="ZZD"), 2.0)
        self.assertAlmostEqual(economy.cumulative_inflation(2029, currency="ZZD"), 1.02**3)
        self.assertAlmostEqual(economy.cumulative_inflation(2029, 7, currency="ZZD"), 1.02**3.5)
        self.assertEqual(economy.inflation(2027), 3.0)  # the reporting currency is untouched

    def test_a_path_block(self):
        model = _model(currencies={"ZZD": {"mode": "path", "paths": {"equity_return": {2028: -20.0}}}})
        self.assertEqual(model.economy.equity_return(2028, currency="ZZD"), -20.0)
        self.assertEqual(model.economy.equity_return(2028), 7.0)

    def test_an_unconfigured_currency_is_an_error(self):
        model = _model()
        with self.assertRaises(MissingCurrencyEconomyError) as caught:
            model.economy.inflation(2027, currency="ZZD")
        self.assertIn("economy.currencies.ZZD", str(caught.exception))
        with self.assertRaises(MissingCurrencyEconomyError):
            model.economy.cumulative_inflation(2030, currency="CAD")
        with self.assertRaises(UnknownCurrencyError):
            model.economy.inflation(2027, currency="QQQ")

    def test_a_block_for_the_reporting_currency_is_an_error(self):
        with self.assertRaises(ValueError) as caught:
            _model(currencies={"USD": {"inflation": 2.0}})
        self.assertIn("reporting currency", str(caught.exception))

    def test_projection_index_reads_the_currencys_cpi(self):
        model = _model(inflation=3.0, currencies={"ZZD": {"inflation": 2.0}})
        self.assertAlmostEqual(model._inflation_since(2026, 2030, "ZZD"), 1.02**4)
        self.assertAlmostEqual(model._inflation_since(2026, 2030, "USD"), 1.03**4)
        self.assertAlmostEqual(model._inflation_since(2026, 2030), 1.03**4)

    def test_the_us_tax_projection_reads_the_usd_cpi_whatever_the_reporting_currency(self):
        cfg = _config(inflation=3.0, currencies={"USD": {"inflation": 1.0}})
        model = LifeModel(start_year=2026, end_year=2035, config=cfg, reporting_currency="ZZD")
        last = max(model.config.model.tax_years)
        self.assertAlmostEqual(model.inflation_factor_for("US", last + 3), 1.01**3)
        self.assertEqual(model.economy.inflation(2027), 3.0)  # the top level is now ZZD's


def _usd_draws(model) -> list[float]:
    return [r for y in range(2026, 2036) for name in RATE_NAMES for r in model.economy.monthly_rates(name, y)]


class TestRngRule(StubCurrencyCase):
    def test_rng_for_is_seeded_from_the_model_seed_and_the_name(self):
        a, b = LifeModel(start_year=2026, seed=3), LifeModel(start_year=2026, seed=3)
        state = a.random.getstate()
        self.assertIs(a.rng_for("fx:USD/ZZD"), a.rng_for("fx:USD/ZZD"))
        self.assertEqual(a.rng_for("fx:USD/ZZD").random(), b.rng_for("fx:USD/ZZD").random())
        self.assertNotEqual(a.rng_for("x").random(), a.rng_for("y").random())
        self.assertNotEqual(LifeModel(start_year=2026, seed=4).rng_for("x").random(), b.rng_for("x").random())
        self.assertEqual(a.random.getstate(), state)  # the main stream drew nothing

    def test_a_second_currency_leaves_the_reporting_draws_unchanged(self):
        alone = _model(seed=11, mode="stochastic")
        expected = _usd_draws(alone)
        state = alone.random.getstate()

        both = _model(
            seed=11,
            mode="stochastic",
            currencies={"ZZD": {"mode": "stochastic", "stochastic": {"inflation_mean": 6.0}}},
            fx={
                "pairs": {
                    "USD/ZZD": {
                        "mode": "stochastic",
                        "rate": 2.0,
                        "volatility": 10.0,
                        "equity_correlation": {"USD": 0.3, "ZZD": -0.2},
                    }
                }
            },
        )
        # Interleave the other currency's draws and the FX walk with the reporting currency's.
        draws = []
        for year in range(2026, 2036):
            both.economy.equity_return(year, currency="ZZD")
            both.fx.rate("USD", "ZZD", year, 6)
            for name in RATE_NAMES:
                draws.extend(both.economy.monthly_rates(name, year))
        self.assertEqual(draws, expected)
        self.assertEqual(both.random.getstate(), state)
        self.assertEqual(set(both._child_rngs), {"economy:ZZD", "fx:USD/ZZD"})

    def test_another_currencys_draws_are_reproducible_and_independent_of_query_order(self):
        def zzd(seed, touch_usd):
            model = _model(seed=seed, mode="stochastic", currencies={"ZZD": {"mode": "stochastic"}})
            if touch_usd:
                _usd_draws(model)
            return [model.economy.equity_return(y, currency="ZZD") for y in range(2026, 2031)]

        self.assertEqual(zzd(5, False), zzd(5, True))
        self.assertNotEqual(zzd(5, False), zzd(6, False))
        usd = _model(seed=5, mode="stochastic", currencies={"ZZD": {"mode": "stochastic"}})
        self.assertNotEqual(zzd(5, False), [usd.economy.equity_return(y) for y in range(2026, 2031)])

    def test_an_unused_series_draws_nothing(self):
        model = _model(
            seed=2,
            mode="stochastic",
            currencies={"ZZD": {"mode": "stochastic"}},
            fx={"pairs": {"USD/ZZD": {"mode": "stochastic", "rate": 2.0, "volatility": 10.0}}},
        )
        model.economy.equity_return(2030)
        self.assertEqual(model.fx.rate("USD", "USD", 2030, 1), 1.0)
        self.assertEqual(model._child_rngs, {})
        self.assertEqual(model.economy._currencies, {})
        self.assertEqual(model.fx._series, {})

    def test_a_seeded_us_run_is_unchanged_by_an_unused_currency(self):
        def run(**extra):
            model = _model(seed=9, mode="stochastic", **extra)
            family = Family(model)
            Person(family, "Alex", 40, 65, Spending(model, base_annual=30000, growth_pct=None))
            return model.run().model_frame.to_dict()

        self.assertEqual(
            run(),
            run(
                currencies={"ZZD": {"mode": "stochastic"}},
                fx={"pairs": {"USD/ZZD": {"mode": "stochastic", "rate": 2.0, "volatility": 10.0}}},
            ),
        )


class TestFxService(StubCurrencyCase):
    def test_a_currency_to_itself_is_exactly_one(self):
        model = _model()
        self.assertIs(model.fx, model.economy.fx)
        self.assertEqual(model.fx.rate("USD", "USD", 2030, 5), 1.0)
        self.assertEqual(model.fx.rate("ZZD", "ZZD"), 1.0)
        self.assertEqual(model.fx.convert(123.45, "USD", "USD"), 123.45)
        self.assertEqual(model.fx.annual_average("USD", "USD", 2030), 1.0)
        self.assertEqual(model.fx._series, {})
        with self.assertRaises(UnknownCurrencyError):
            model.fx.rate("QQQ", "QQQ")

    def test_fixed_pair_and_its_inverse(self):
        model = _model(fx={"cost_pct": 0.5, "pairs": {"USD/ZZD": {"rate": 4.0}}})
        fx = model.fx
        self.assertEqual(fx.rate("USD", "ZZD", 2027, 3), 4.0)
        self.assertEqual(fx.rate("ZZD", "USD", 2027, 3), 0.25)
        self.assertEqual(fx.rate("USD", "ZZD"), 4.0)  # the current month
        self.assertEqual(fx.convert(10.0, "USD", "ZZD"), 40.0)
        self.assertEqual(fx.convert(10.0, "ZZD", "USD", when=(2030, 1)), 2.5)
        self.assertEqual(fx.convert(10.0, "ZZD", "USD", when="2030-01"), 2.5)
        self.assertEqual(fx.annual_average("ZZD", "USD", 2030), 0.25)
        self.assertEqual(fx.cost_pct, 0.5)

    def test_a_missing_pair_is_an_error(self):
        model = _model()
        with self.assertRaises(MissingFxPairError) as caught:
            model.fx.rate("USD", "ZZD", 2027, 1)
        self.assertIn("economy.fx.pairs['USD/ZZD']", str(caught.exception))
        with self.assertRaises(MissingFxPairError):
            model.fx.convert(1.0, "ZZD", "CAD")
        with self.assertRaises(ValueError):
            _model(fx={"pairs": {"USD/ZZD": {"rate": 4.0}}}).fx.rate("USD", "ZZD", 2027, 13)

    def test_two_other_currencies_convert_through_the_reporting_currency(self):
        # USD reports; 4 ZZD and 1.25 CAD per USD (ZZD 5 in June 2027): 1 ZZD is 1.25 / 4 = 0.3125 CAD (0.25 in June).
        pairs = {"USD/ZZD": {"mode": "path", "rate": 4.0, "paths": {"2027-06": 5.0}}, "CAD/USD": {"rate": 0.8}}
        fx = _model(fx={"pairs": pairs}).fx
        self.assertAlmostEqual(fx.rate("ZZD", "CAD", 2027, 3), 0.3125, places=12)
        self.assertAlmostEqual(fx.rate("ZZD", "CAD", 2027, 6), 0.25, places=12)
        self.assertAlmostEqual(fx.rate("CAD", "ZZD", 2027, 6), 4.0, places=12)
        self.assertEqual(
            fx.rate("ZZD", "CAD", 2027, 3), fx.rate("ZZD", "USD", 2027, 3) * fx.rate("USD", "CAD", 2027, 3)
        )
        self.assertAlmostEqual(fx.convert(100.0, "CAD", "ZZD", when=(2027, 3)), 320.0, places=9)
        self.assertAlmostEqual(fx.annual_average("ZZD", "CAD", 2027), (11 * 0.3125 + 0.25) / 12, places=12)
        # A direct pair wins over the route through the reporting currency.
        direct = _model(fx={"pairs": {**pairs, "ZZD/CAD": {"rate": 0.3}}}).fx
        self.assertEqual(direct.rate("ZZD", "CAD", 2027, 6), 0.3)
        # With no CAD pair there is no route, and the error names both ways to add one.
        with self.assertRaises(MissingFxPairError) as caught:
            _model(fx={"pairs": {"USD/ZZD": {"rate": 4.0}}}).fx.rate("ZZD", "CAD", 2027, 1)
        self.assertIn("economy.fx.pairs['ZZD/CAD']", str(caught.exception))
        self.assertIn("reporting currency, USD", str(caught.exception))

    def test_a_cross_rate_of_stochastic_legs_is_the_product_of_their_walks(self):
        pairs = {
            "USD/ZZD": {"mode": "stochastic", "rate": 4.0, "volatility": 10.0},
            "USD/CAD": {"mode": "stochastic", "rate": 1.25, "volatility": 8.0},
        }
        currencies = {"ZZD": {}, "CAD": {}}
        first = _model(seed=3, fx={"pairs": pairs}, currencies=currencies).fx
        second = _model(seed=3, fx={"pairs": pairs}, currencies=currencies).fx
        # Asked in another order, the second model gives the same cross rates.
        second.rate("USD", "CAD", 2029, 12)
        for year, month in ((2026, 5), (2027, 1), (2029, 12)):
            cross = first.rate("ZZD", "CAD", year, month)
            self.assertEqual(cross, first.rate("ZZD", "USD", year, month) * first.rate("USD", "CAD", year, month))
            self.assertEqual(cross, second.rate("ZZD", "CAD", year, month))

    def test_path_levels(self):
        model = _model(fx={"pairs": {"USD/ZZD": {"mode": "path", "rate": 4.0, "paths": {2028: 5.0, "2028-06": 5.5}}}})
        fx = model.fx
        self.assertEqual(fx.rate("USD", "ZZD", 2027, 6), 4.0)
        self.assertEqual(fx.rate("USD", "ZZD", 2028, 5), 5.0)
        self.assertEqual(fx.rate("USD", "ZZD", 2028, 6), 5.5)
        self.assertEqual(fx.rate("ZZD", "USD", 2028, 6), 1 / 5.5)
        self.assertAlmostEqual(fx.annual_average("USD", "ZZD", 2028), (11 * 5.0 + 5.5) / 12)
        self.assertAlmostEqual(fx.annual_average("ZZD", "USD", 2028), (11 / 5.0 + 1 / 5.5) / 12)

    def test_stochastic_drift_is_the_inflation_difference(self):
        model = _model(
            inflation=3.0,
            currencies={"ZZD": {"inflation": 5.0}},
            fx={"pairs": {"USD/ZZD": {"mode": "stochastic", "rate": 2.0}}},  # no volatility
        )
        fx = model.fx
        self.assertEqual(fx.rate("USD", "ZZD", 2026, 1), 2.0)  # the first month is the configured rate
        self.assertAlmostEqual(fx.rate("USD", "ZZD", 2026, 12), 2.0 * (1.05 / 1.03) ** (11 / 12))
        self.assertAlmostEqual(fx.rate("USD", "ZZD", 2031, 1), 2.0 * (1.05 / 1.03) ** 5)
        self.assertAlmostEqual(fx.rate("ZZD", "USD", 2031, 1), 1 / (2.0 * (1.05 / 1.03) ** 5))

    def test_stochastic_walk_starts_at_the_first_simulated_month(self):
        cfg = _config(
            currencies={"ZZD": {"inflation": 5.0}}, fx={"pairs": {"USD/ZZD": {"mode": "stochastic", "rate": 2.0}}}
        )
        model = LifeModel(start="2026-07", end_year=2030, config=cfg)
        self.assertEqual(model.fx.rate("USD", "ZZD", 2026, 7), 2.0)
        self.assertEqual(model.fx.rate("USD", "ZZD", 2026, 1), 2.0)
        self.assertAlmostEqual(model.fx.rate("USD", "ZZD", 2027, 7), 2.0 * (1.05 / 1.03))

    def test_stochastic_volatility_and_equity_correlation(self):
        def build(rho, seed=4):
            return _model(
                seed=seed,
                mode="stochastic",
                currencies={"ZZD": {"inflation": 3.0}},
                fx={
                    "pairs": {
                        "USD/ZZD": {
                            "mode": "stochastic",
                            "rate": 2.0,
                            "volatility": 12.0,
                            "equity_correlation": {"USD": rho},
                        }
                    }
                },
            )

        # Fully correlated: each month's log change is the drift plus sigma times the U.S. equity shock.
        model = build(1.0)
        economy = model.economy
        stochastic = model.config.economy.stochastic
        sigma = 0.12 / math.sqrt(12)
        previous = 2.0
        for month in range(2, 13):
            level = model.fx.rate("USD", "ZZD", 2026, month)
            equity_z = (
                economy.monthly_rate("equity_return", 2026, month) - annual_to_monthly(stochastic.equity_mean)
            ) / (stochastic.equity_vol / math.sqrt(12))
            # ZZD's fixed 3% CPI over the U.S. month's drawn CPI.
            drift = math.log1p(annual_to_monthly(3.0) / 100) - math.log1p(
                economy.monthly_rate("inflation", 2026, month) / 100
            )
            self.assertAlmostEqual(math.log(level / previous), drift + sigma * equity_z)
            previous = level
        # Uncorrelated draws differ from correlated ones, and are reproducible.
        self.assertEqual(build(0.0).fx.rate("USD", "ZZD", 2030, 6), build(0.0).fx.rate("USD", "ZZD", 2030, 6))
        self.assertNotEqual(build(0.0).fx.rate("USD", "ZZD", 2030, 6), build(1.0).fx.rate("USD", "ZZD", 2030, 6))
        # The walk does not depend on which year is asked for first.
        a, b = build(0.0), build(0.0)
        late = a.fx.rate("USD", "ZZD", 2033, 12)
        for year in range(2026, 2034):
            b.fx.rate("USD", "ZZD", year, 1)
        self.assertEqual(b.fx.rate("USD", "ZZD", 2033, 12), late)

    def test_realized_mode_reads_the_packaged_history(self):
        with self.assertRaises(ValueError) as caught:
            _model(fx={"pairs": {"USD/ZZD": {"mode": "realized", "rate": 4.0}}}).fx.rate("USD", "ZZD", 2026, 1)
        self.assertIn("realized_fx.yaml", str(caught.exception))
        tables = {"ZZD/USD": {"monthly": {"2026-02": 0.2}, "annual_average": {2027: 0.4}}}
        with mock.patch.object(fx_module, "_realized_fx_tables", return_value=tables):
            fx = _model(fx={"pairs": {"USD/ZZD": {"mode": "realized", "rate": 4.0}}}).fx
            self.assertEqual(fx.rate("USD", "ZZD", 2026, 2), 5.0)  # the inverse of the stored pair
            self.assertEqual(fx.rate("USD", "ZZD", 2026, 3), 4.0)  # past the history: the configured rate
            self.assertEqual(fx.rate("USD", "ZZD", 2027, 8), 2.5)  # the annual average
        self.assertIsNone(fx_module.realized_fx("USD", "ZZD"))  # the packaged stub is empty


#: A pack's realized FX history of ZZD in USD.
ZZ_HISTORY = {"ZZD/USD": {"monthly": {"2026-02": 0.2}, "annual_average": {2027: 0.4}}}


class TestPackRealizedFx(unittest.TestCase):
    """A country pack supplies its own realized FX history (``Country.realized_fx``) without editing the neutral
    file."""

    def register(self, realized_fx) -> None:
        from ..countries import Country, register_country, unregister_country

        register_country(Country(code="ZZ", name="Zedland", currency=ZZD, realized_fx=realized_fx), test_only=True)
        self.addCleanup(unregister_country, "ZZ")

    def test_a_pack_s_history_is_read_like_the_neutral_file_s(self):
        self.register(lambda: ZZ_HISTORY)
        fx = _model(fx={"pairs": {"USD/ZZD": {"mode": "realized", "rate": 4.0}}}).fx
        self.assertEqual(fx.rate("USD", "ZZD", 2026, 2), 5.0)  # the inverse of the stored pair
        self.assertEqual(fx.rate("USD", "ZZD", 2026, 3), 4.0)  # past the history: the configured rate
        self.assertEqual(fx.rate("USD", "ZZD", 2027, 8), 2.5)  # the annual average

    def test_a_pair_given_twice_is_an_error_naming_both_sources(self):
        self.register(ZZ_HISTORY)  # a mapping works as well as a callable
        tables = {"USD/ZZD": {"monthly": {"2026-02": 5.0}}}
        given_twice = r"config/data/realized_fx\.yaml and in the ZZ pack's realized_fx"
        with (
            mock.patch.object(fx_module, "_realized_fx_tables", return_value=tables),
            self.assertRaisesRegex(ValueError, given_twice),
        ):
            fx_module.realized_fx("USD", "ZZD")

    def test_a_pair_two_packs_give_is_an_error_naming_both(self):
        from ..countries import Country, register_country, unregister_country

        self.register(ZZ_HISTORY)
        register_country(Country(code="ZX", name="Zedex", currency=ZZD, realized_fx=ZZ_HISTORY), test_only=True)
        self.addCleanup(unregister_country, "ZX")
        with self.assertRaisesRegex(ValueError, r"the ZZ pack's realized_fx and in the ZX pack's realized_fx"):
            fx_module.realized_fx("USD", "ZZD")

    def test_a_removed_pack_s_history_is_gone(self):
        from ..countries import Country, register_country, unregister_country

        register_country(Country(code="ZZ", name="Zedland", currency=ZZD, realized_fx=ZZ_HISTORY), test_only=True)
        try:
            self.assertIsNotNone(fx_module.realized_fx("USD", "ZZD"))
        finally:
            unregister_country("ZZ")
        self.assertIsNone(fx_module.realized_fx("USD", "ZZD"))


class TestRealTerms(unittest.TestCase):
    def test_real_terms_deflates_by_the_reporting_cpi_and_real_dollars_is_an_alias(self):
        model = _model(inflation=4.0)
        family = Family(model)
        Person(family, "Alex", 40, 65, Spending(model, base_annual=30000, growth_pct=None))
        result = model.run()
        self.assertAlmostEqual(result.deflators[2030], 1.04**4)
        real = result.real_terms()
        self.assertTrue(real.real)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            alias = result.real_dollars()
        self.assertTrue(alias.model_frame.equals(real.model_frame))
        self.assertTrue(alias.ledger.equals(real.ledger))
        self.assertIs(real.real_terms(), real)


class TestRealizedSeriesShape(unittest.TestCase):
    def test_the_file_is_per_currency_and_the_flat_shape_is_usd(self):
        self.assertIn("sp500_total_return_pct", realized_series())
        self.assertEqual(realized_series("USD"), realized_series())
        with self.assertRaises(ValueError):
            realized_series("CAD")
        flat = {"cpi_u_annual_average": {2020: 1.0}}
        self.assertEqual(realized_series_by_currency(flat), {"USD": flat})
        self.assertEqual(realized_series_by_currency({"USD": flat, "CAD": {}}), {"USD": flat, "CAD": {}})

    def test_the_default_currency_is_the_file_s(self):
        self.assertEqual(default_realized_currency(), "USD")
        self.assertEqual(realized_series(), realized_series(default_realized_currency()))
        flat = {"cpi_u_annual_average": {2020: 1.0}}
        self.assertEqual(realized_series_by_currency({"default_currency": "CAD", "CAD": flat}), {"CAD": flat})
        self.assertEqual(realized_series_by_currency(flat, "CAD"), {"CAD": flat})


if __name__ == "__main__":
    unittest.main()
