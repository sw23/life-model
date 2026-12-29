# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The stochastic economy's draws: the configured correlations and autocorrelations, checked exactly.

Every shock is a linear function of the independent standard normals the economy draws. :func:`_loadings` recovers that
function by feeding the economy one unit impulse at a time, so variances and correlations are sums of products and need
no sampling. The expected values are the textbook moments of correlated AR(1) series:

* a series ``z' = phi * z + sqrt(1 - phi^2) * e`` has variance 1 in every month when it starts with variance 1;
* two of them, with shocks correlated ``r``, correlate ``r * sqrt((1 - a^2)(1 - b^2)) / (1 - a * b)``.
"""

import math
import unittest
from random import Random
from types import SimpleNamespace
from typing import cast

from pydantic import ValidationError

from ..config.financial_config import FinancialConfig
from ..config.models import CurrencyEconomyConfig, StochasticEconomyConfig
from ..correlation import correlation_factor, correlation_problem
from ..economy import CurrencyEconomy, annual_to_monthly
from ..model import LifeModel

CORRELATED = ("equity_return", "bond_return", "inflation")
#: Independent normals the economy draws each month.
DRAWS_A_MONTH = 6


class _Impulse:
    """A generator whose draw number ``index`` is 1 and every other draw 0."""

    def __init__(self, index: int):
        self.index = index
        self.drawn = 0

    def gauss(self, _mean: float, _sd: float) -> float:
        value = 1.0 if self.drawn == self.index else 0.0
        self.drawn += 1
        return value


def _config(correlations=(0.1, -0.1, -0.2), autocorrelation=None) -> CurrencyEconomyConfig:
    equity_bond, equity_inflation, bond_inflation = correlations
    return CurrencyEconomyConfig(
        mode="stochastic",
        stochastic=StochasticEconomyConfig(
            equity_bond_correlation=equity_bond,
            equity_inflation_correlation=equity_inflation,
            bond_inflation_correlation=bond_inflation,
            autocorrelation=autocorrelation or {},
        ),
    )


def _shocks(config: CurrencyEconomyConfig, rng) -> dict[str, list[float]]:
    """The first year's standardized shocks of the three correlated series."""
    economy = CurrencyEconomy(cast(LifeModel, SimpleNamespace(random=rng)), "USD", config)
    economy.ensure_year(2026)
    s = config.stochastic
    scale = {
        "equity_return": (s.equity_mean, s.equity_vol),
        "bond_return": (s.bond_mean, s.bond_vol),
        "inflation": (s.inflation_mean, s.inflation_vol),
    }
    return {
        name: [(r - annual_to_monthly(mean)) / (vol / math.sqrt(12)) for r in economy.monthly_by_year[2026][name]]
        for name, (mean, vol) in scale.items()
    }


def _loadings(config: CurrencyEconomyConfig) -> list[dict[str, list[float]]]:
    """``[impulse] -> {series: [twelve months]}``: how each month's shock loads on each independent normal."""
    return [_shocks(config, _Impulse(i)) for i in range(12 * DRAWS_A_MONTH)]


def _covariance(loadings, a: str, b: str, month: int) -> float:
    return sum(row[a][month - 1] * row[b][month - 1] for row in loadings)


def _pairs(correlations):
    return dict(
        zip(
            (("equity_return", "bond_return"), ("equity_return", "inflation"), ("bond_return", "inflation")),
            correlations,
            strict=True,
        )
    )


class TestCorrelatedDraws(unittest.TestCase):
    def test_every_valid_set_is_drawn_as_asked(self):
        for correlations in (
            (0.1, -0.1, -0.2),  # packaged
            (0.999, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0),
            (0.0, -1.0, 0.0),
            (1.0, 0.4, 0.4),
            (-1.0, 0.4, -0.4),
            (1.0, 1.0, 1.0),
            (-1.0, -1.0, 1.0),
            (0.6, 0.8, 0.96),  # 0.6 * 0.8 + 0.8 * 0.6: no freedom left, though none of the three is 1
            (0.6, 0.8, 0.0),
        ):
            loadings = _loadings(_config(correlations))
            for month in (1, 12):
                with self.subTest(correlations=correlations, month=month):
                    for name in CORRELATED:
                        self.assertAlmostEqual(_covariance(loadings, name, name, month), 1.0, places=9)
                    for (a, b), r in _pairs(correlations).items():
                        self.assertAlmostEqual(_covariance(loadings, a, b, month), r, places=7)

    def test_perfectly_correlated_series_move_together_every_month(self):
        shocks = _shocks(_config((-1.0, 0.0, 0.0)), Random(5))
        for equity, bond in zip(shocks["equity_return"], shocks["bond_return"], strict=True):
            self.assertAlmostEqual(equity, -bond)

    def test_equity_is_the_same_whatever_its_correlation(self):
        # A seed's equity path can be compared across correlations, the perfect one included.
        packaged = _shocks(_config(), Random(5))["equity_return"]
        for correlations in ((0.9, 0.0, 0.0), (1.0, 0.0, 0.0), (0.6, 0.8, 0.96)):
            for want, got in zip(packaged, _shocks(_config(correlations), Random(5))["equity_return"], strict=True):
                self.assertAlmostEqual(want, got)

    def test_the_default_draws_of_a_seed(self):
        # Stored studies rest on these: a seed's packaged draws do not change.
        model = LifeModel(start_year=2026, end_year=2027, seed=42, scenario="stochastic")
        expected = {
            "equity_return": [-0.05851489053026393, 2.004395179271623, 3.4087340184401302],
            "bond_return": [-0.02248456139108762, -0.08934122466721889, 0.5001081441499021],
            "inflation": [0.22009509472493358, 0.16260514919900823, -0.10313056612772564],
            # 3% a year is 0.2466269772 a month, plus the shocks 0.1013226232, 0.0167265282 and -0.1464538978.
            "cash_yield": [0.34794960039350986, 0.2633535054295489, 0.1001730794789645],
        }
        for name, months in expected.items():
            for want, got in zip(months, model.economy.monthly_rates(name, 2026)[:3], strict=True):
                self.assertAlmostEqual(want, got, places=12)


class TestImpossibleCorrelations(unittest.TestCase):
    def test_the_limit_is_the_smallest_eigenvalue(self):
        # With 0.6 and 0.8 the third is at most 0.96. Past it by d, the smallest eigenvalue is about -0.89 d
        # (determinant -0.96 d over the 1.0784 of the other two eigenvalues); the tolerance is 1e-9.
        for past, accepted in ((-1e-3, True), (0.0, True), (1.0e-9, True), (1.3e-9, False), (1e-4, False)):
            with self.subTest(past=past):
                values = (0.6, 0.8, 0.96 + past)
                self.assertEqual(correlation_problem(values) is None, accepted)
                if accepted:
                    _config(values)
                else:
                    self.assertRaises(ValidationError, _config, values)

    def test_the_message_names_the_values_and_the_packaged_ones(self):
        with self.assertRaises(ValidationError) as caught:
            StochasticEconomyConfig(equity_bond_correlation=0.996)
        message = str(caught.exception)
        self.assertIn("equity_bond_correlation 0.996", message)
        self.assertIn("equity_inflation_correlation -0.1 (packaged)", message)
        self.assertIn("bond_inflation_correlation -0.2 (packaged)", message)
        # 0.02 +- sqrt(0.99 * 0.96), rounded toward the inside.
        self.assertIn("equity_bond_correlation from -0.9548 to 0.9948", message)
        self.assertNotIn("equity_inflation_correlation from", message)
        for limit in (-0.9548, 0.9948):
            StochasticEconomyConfig(equity_bond_correlation=limit)

    def test_a_scenario_with_an_impossible_set_is_refused(self):
        for block in (
            {"stochastic": {"equity_bond_correlation": 1.0}},
            {
                "currencies": {
                    "CAD": {"stochastic": {"equity_bond_correlation": 0.9, "equity_inflation_correlation": 0.9}}
                }
            },
        ):
            with self.subTest(block=block), self.assertRaisesRegex(ValueError, "cannot hold together"):
                FinancialConfig().apply_scenario("test", {"economy": block})

    def test_values_changed_after_validation_are_not_drawn_as_independent(self):
        config = _config()
        config.stochastic.equity_bond_correlation = 1.0
        with self.assertRaisesRegex(ValueError, "cannot hold together"):
            _shocks(config, Random(1))

    def test_the_only_value_left_is_named(self):
        # Equity and inflation move together, so bonds must have the same correlation with both.
        problem = correlation_problem((0.3, 1.0, 0.5))
        assert problem is not None
        self.assertIn("equity_bond_correlation 0.5", problem.fix)

    def test_the_factor_refuses_what_is_not_a_correlation_matrix(self):
        with self.assertRaises(ValueError):
            correlation_factor([[1.0, 0.9, 0.9], [0.9, 1.0, -0.5], [0.9, -0.5, 1.0]])


class TestAutocorrelatedDraws(unittest.TestCase):
    def test_every_month_has_the_configured_volatility(self):
        for phi in (0.1, 0.8, -0.5):
            loadings = _loadings(_config(autocorrelation={"equity_return": phi}))
            for month in (1, 2, 3, 12):
                with self.subTest(phi=phi, month=month):
                    self.assertAlmostEqual(_covariance(loadings, "equity_return", "equity_return", month), 1.0)

    def test_the_correlation_is_the_same_in_every_month(self):
        # Equity 0.8 and bonds 0.5: 0.5 * sqrt(0.36 * 0.75) / (1 - 0.4) = 0.4330127. Equity and inflation (no
        # autocorrelation): -0.2 * 0.6 = -0.12. Bonds and inflation: -0.4 * sqrt(0.75) = -0.3464102.
        loadings = _loadings(_config((0.5, -0.2, -0.4), {"equity_return": 0.8, "bond_return": 0.5}))
        for month in (1, 2, 12):
            for (a, b), r in _pairs((0.4330127, -0.12, -0.3464102)).items():
                with self.subTest(month=month, pair=(a, b)):
                    self.assertAlmostEqual(_covariance(loadings, a, b, month), r, places=7)

    def test_series_with_the_same_autocorrelation_keep_the_configured_correlation(self):
        same = dict.fromkeys(CORRELATED, 0.8)
        for correlations in ((0.5, -0.2, -0.4), (1.0, 0.0, 0.0)):
            loadings = _loadings(_config(correlations, same))
            for month in (1, 12):
                for (a, b), r in _pairs(correlations).items():
                    with self.subTest(month=month, pair=(a, b)):
                        self.assertAlmostEqual(_covariance(loadings, a, b, month), r, places=7)

    def test_neighboring_months_have_the_configured_autocorrelation(self):
        loadings = _loadings(_config(autocorrelation={"equity_return": 0.8}))
        for month in (1, 2, 11):
            lagged = sum(row["equity_return"][month - 1] * row["equity_return"][month] for row in loadings)
            self.assertAlmostEqual(lagged, 0.8)

    def test_a_year_goes_on_from_the_last_one(self):
        economy = CurrencyEconomy(
            cast(LifeModel, SimpleNamespace(random=_Impulse(11 * DRAWS_A_MONTH))),
            "USD",
            _config(autocorrelation={"equity_return": 0.8}),
        )
        economy.ensure_year(2026)
        economy.ensure_year(2027)
        # An impulse in December loads sqrt(1 - 0.8^2) = 0.6 then and 0.8 * 0.6 the next month.
        self.assertAlmostEqual(economy.equity_shocks[2026][11], 0.6)
        self.assertAlmostEqual(economy.equity_shocks[2027][0], 0.48)


if __name__ == "__main__":
    unittest.main()
