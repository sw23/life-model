# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The economy's market mortgage rate (``mortgage_rate``): a spread over the long rate the bond series implies, with
a floor, in every economy mode, read for years already simulated, and what a ``refinance`` without a rate takes.

The long rate is the bond series' level (its configured return: a bond held at a constant yield returns its
yield), moved each month by the bond return's surprise through a duration and reverting to the level. The series
draws nothing: the fingerprints below pin every other series and the model's random stream for these seeds, the
values an economy without a mortgage series resolves.
"""

import copy
import hashlib
import itertools
import statistics
import unittest
import warnings

from ..config.financial_config import FinancialConfig
from ..economy import DRAWN_RATE_NAMES, RATE_NAMES
from ..model import LifeModel
from ..spec import HouseholdSpec, build_model, validate_spec
from ..spec.validate import ERROR
from .spec_helpers import fixture_config, minimal

#: The economy blocks and seeds the fingerprints were taken with (their cash earned 0%).
CASES = {
    "stochastic": {"mode": "stochastic", "stochastic": {"cash_yield_mean": 0.0}},
    "stochastic_ar": {
        "mode": "stochastic",
        "stochastic": {"cash_yield_mean": 0.0, "autocorrelation": {"bond_return": 0.5, "equity_return": 0.2}},
    },
    "fixed": {"mode": "fixed", "cash_yield": 0.0},
    "path": {
        "mode": "path",
        "cash_yield": 0.0,
        "paths": {"bond_return": {2030: -8.0, "2031-03": 1.5}, "equity_return": {2029: -30.0}},
    },
}
#: sha256 (first 16 hex digits) of every monthly value and annual rate of the six drawn series, 2026-2065, each
#: rounded to 10 decimals, then the model's next ``random()``: what an economy without ``mortgage_rate`` resolves.
#: ``stochastic_ar`` starts from the series' long-run distribution: its values are those of a start at zero plus
#: ``phi^n`` times the difference of the two first months.
FINGERPRINTS = {
    "stochastic:1": "161788b03f7ead0e",
    "stochastic:7": "991f46282c8f5160",
    "stochastic:42": "061f01a82211f38c",
    "stochastic_ar:1": "cc69557669163151",
    "stochastic_ar:7": "9746d2243413d0d5",
    "stochastic_ar:42": "5713a721b590d614",
    "fixed:1": "03d0452bebcbf750",
    "fixed:7": "b033b4cbaa7f6256",
    "fixed:42": "48b6c72085319433",
    "path:1": "6991c0ed010b062e",
    "path:7": "041a2c32f611b57c",
    "path:42": "196ab290b9510a7b",
}


def _config(**economy):
    cfg = FinancialConfig()
    cfg.apply_scenario("test", {"economy": economy})
    return cfg


def _model(economy, seed=1, end=2065):
    return LifeModel(start_year=2026, end_year=end, config=_config(**copy.deepcopy(economy)), seed=seed)


class TestExistingSeriesUnchanged(unittest.TestCase):
    def test_the_drawn_series_and_the_random_stream_are_bit_identical(self):
        self.assertEqual(
            DRAWN_RATE_NAMES,
            ("inflation", "wage_growth", "equity_return", "bond_return", "cash_yield", "home_appreciation"),
        )
        self.assertEqual(RATE_NAMES, (*DRAWN_RATE_NAMES, "mortgage_rate"))
        for case, economy in CASES.items():
            for seed in (1, 7, 42):
                with self.subTest(case=case, seed=seed):
                    model = _model(economy, seed)
                    years = range(2026, 2066)
                    for year in years:
                        model.economy.rate("mortgage_rate", year)  # resolve the new series too
                    values = [
                        repr(round(v, 10))
                        for y in years
                        for n in DRAWN_RATE_NAMES
                        for v in model.economy.monthly_rates(n, y)
                    ]
                    values += [repr(round(model.economy.rate(n, y), 10)) for y in years for n in DRAWN_RATE_NAMES]
                    values.append(repr(model.random.random()))
                    digest = hashlib.sha256("\n".join(values).encode()).hexdigest()[:16]
                    self.assertEqual(digest, FINGERPRINTS[f"{case}:{seed}"])

    def test_its_parameters_move_nothing_else(self):
        base = _model(CASES["stochastic"], 3, end=2040)
        other = _model(
            {
                **CASES["stochastic"],
                "mortgage": {"spread": 3.0, "floor": 5.0, "bond_duration": 2.0, "persistence": 0.5},
            },
            3,
            end=2040,
        )
        for year in range(2026, 2041):
            for name in DRAWN_RATE_NAMES:
                self.assertEqual(base.economy.monthly_rates(name, year), other.economy.monthly_rates(name, year))
        self.assertNotEqual(base.economy.mortgage_rate(2035), other.economy.mortgage_rate(2035))


class TestTheSeries(unittest.TestCase):
    def test_fixed_mode_is_the_bond_level_plus_the_spread(self):
        model = _model({"mode": "fixed", "bond_return": 3.0})
        for year in (2026, 2040):
            self.assertAlmostEqual(model.economy.mortgage_rate(year), 4.7, places=9)
            self.assertAlmostEqual(model.economy.mortgage_rate(year, 7), 4.7, places=9)

    def test_the_floor(self):
        model = _model({"mode": "fixed", "bond_return": 0.0, "mortgage": {"floor": 2.5}})
        self.assertAlmostEqual(model.economy.mortgage_rate(2030), 2.5, places=9)

    def test_stochastic_rates_vary_revert_and_move_against_bond_returns(self):
        model = _model(CASES["stochastic"], 11, end=2125)
        years = range(2026, 2126)
        rates = [model.economy.mortgage_rate(y) for y in years]
        bonds = [model.economy.rate("bond_return", y) for y in years]
        self.assertGreater(statistics.pstdev(rates), 0.3)
        self.assertLess(abs(statistics.fmean(rates) - 4.7), 1.0)
        self.assertGreaterEqual(min(rates), 2.5 - 1e-9)
        changes = [b - a for a, b in itertools.pairwise(rates)]
        self.assertLess(statistics.correlation(changes, bonds[1:]), -0.5)

    def test_path_mode_takes_a_mortgage_rate_path(self):
        model = _model({"mode": "path", "paths": {"mortgage_rate": {2028: 6.5}}})
        self.assertAlmostEqual(model.economy.mortgage_rate(2028), 6.5, places=9)
        self.assertAlmostEqual(model.economy.mortgage_rate(2029), 4.7, places=9)

    def test_another_currency_has_its_own(self):
        cfg = _config(currencies={"CAD": {"mode": "fixed", "bond_return": 4.0}})
        model = LifeModel(start_year=2026, end_year=2030, config=cfg)
        self.assertAlmostEqual(model.economy.mortgage_rate(2027, currency="CAD"), 5.7, places=9)


def _homeowner(event: dict) -> dict:
    data = minimal(
        housing=[
            {
                "kind": "home",
                "id": "home",
                "purchase_price": 300000,
                "expenses": {},
                "mortgage": {"original_amount": 200000, "term_months": 360, "rate_pct": 7, "pmi": False},
            }
        ]
    )
    data["meta"]["end_year"] = 2028
    data["events"] = [
        {
            "id": "refi",
            "action": "refinance",
            "person": "alex",
            "debt": "home",
            "at": {"year": 2027, "month": 3},
            **event,
        }
    ]
    return data


def _run(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), config=fixture_config())
    model.run()
    return model


class TestRefinance(unittest.TestCase):
    def test_without_a_rate_the_market_rate_of_the_month(self):
        model = _run(_homeowner({"term_years": 30}))
        mortgage = model.household.items["home"].mortgage
        self.assertAlmostEqual(mortgage.yearly_interest_rate, round(model.economy.mortgage_rate(2027, 3), 3))
        self.assertAlmostEqual(mortgage.yearly_interest_rate, 4.7)

    def test_an_explicit_rate_is_kept(self):
        model = _run(_homeowner({"term_years": 30, "rate_pct": 5.25}))
        self.assertAlmostEqual(model.household.items["home"].mortgage.yearly_interest_rate, 5.25)

    def test_a_car_loan_needs_a_rate(self):
        data = minimal(
            debts=[
                {"kind": "car", "id": "car", "original_amount": 20000, "balance": 15000, "rate_pct": 8, "term_years": 5}
            ]
        )
        data["events"] = [
            {"action": "refinance", "person": "alex", "debt": "car", "term_years": 3, "at": {"year": 2027}}
        ]
        findings = validate_spec(data, config=fixture_config())
        self.assertTrue(any(f.level == ERROR and "rate_pct" in f.path for f in findings), findings)


if __name__ == "__main__":
    unittest.main()
