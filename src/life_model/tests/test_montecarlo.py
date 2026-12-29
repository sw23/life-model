# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tests for the Monte Carlo runner and result API."""

import os
import unittest

import pandas as pd

from ..account.bank import BankAccount
from ..api import montecarlo_summary
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..montecarlo import MonteCarlo, MonteCarloResult
from ..people.family import Family
from ..people.person import Person, Spending


def _build_trial(seed: int) -> LifeModel:
    """Top-level (picklable) factory: a stochastic-economy model with an interest-bearing bank.

    The bank's interest defers to the economy's (stochastic) cash yield, so the collected
    ``Bank Balance`` varies from trial to trial and reflects the random draws.
    """
    cfg = FinancialConfig()
    cfg.apply_scenario(
        "mc", {"economy": {"mode": "stochastic", "stochastic": {"cash_yield_mean": 3.0, "cash_yield_vol": 2.0}}}
    )
    model = LifeModel(start_year=2026, end_year=2035, config=cfg, seed=seed)
    family = Family(model)
    person = Person(family, "A", 30, 65, Spending(model, base_annual=0))
    BankAccount(person, company="Bank", balance=10000)
    return model


class _FailsInAWorker:
    """A picklable factory that builds :func:`_build_trial` in the process that made it and raises in any other."""

    def __init__(self):
        self.parent = os.getpid()

    def __call__(self, seed: int) -> LifeModel:
        if os.getpid() != self.parent:
            raise RuntimeError("not in the parent process")
        return _build_trial(seed)


class TestMonteCarlo(unittest.TestCase):
    def test_runs_all_trials(self):
        result = MonteCarlo(_build_trial, n=20, seed=42, workers=1).run()
        self.assertIsInstance(result, MonteCarloResult)
        self.assertEqual(result.num_trials, 20)
        self.assertEqual(result.years[0], 2026)
        self.assertEqual(result.years[-1], 2035)

    def test_reproducible_under_master_seed(self):
        a = MonteCarlo(_build_trial, n=15, seed=99, workers=1).run()
        b = MonteCarlo(_build_trial, n=15, seed=99, workers=1).run()
        self.assertTrue(a.percentiles("Bank Balance").equals(b.percentiles("Bank Balance")))
        # A different master seed yields different draws.
        c = MonteCarlo(_build_trial, n=15, seed=1234, workers=1).run()
        self.assertFalse(a.mean("Bank Balance").equals(c.mean("Bank Balance")))

    def test_percentiles_shape_and_order(self):
        result = MonteCarlo(_build_trial, n=30, seed=7, workers=1).run()
        frame = result.percentiles("Bank Balance", [10, 50, 90])
        self.assertEqual(list(frame.columns), ["p10", "p50", "p90"])
        self.assertEqual(len(frame), len(result.years))
        # Percentiles are monotone non-decreasing across the requested levels.
        self.assertTrue((frame["p10"] <= frame["p50"]).all())
        self.assertTrue((frame["p50"] <= frame["p90"]).all())

    def test_a_fractional_percentile_keeps_its_name_and_its_column(self):
        # Final values 0, 1, ..., 1000: percentile p is 10 p.
        study = MonteCarloResult([pd.DataFrame({"Year": [2026], "Net Worth": [float(x)]}) for x in range(1001)])
        frame = study.percentiles("Net Worth", [2, 2.5, 97.5, 99, 99.9, 99.99999, 100.0])
        self.assertEqual(list(frame.columns), ["p2", "p2.5", "p97.5", "p99", "p99.9", "p99.99999", "p100"])
        for got, want in zip(frame.iloc[0], [20, 25, 975, 990, 999, 999.9999, 1000], strict=True):
            self.assertAlmostEqual(got, want)

    def test_the_summary_names_fractional_percentiles(self):
        study = MonteCarloResult([pd.DataFrame({"Year": [2026], "Net Worth": [float(x)]}) for x in range(1001)])
        worth = montecarlo_summary(study, percentiles=[2, 2.5, 50.0])["final_net_worth"]
        self.assertEqual(worth, {"p2": 20.0, "p2.5": 25.0, "p50": 500.0})
        self.assertEqual(list(montecarlo_summary(study)["final_net_worth"]), ["p10", "p50", "p90"])

    def test_the_fan_chart_names_fractional_percentiles(self):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        study = MonteCarloResult([pd.DataFrame({"Year": [2026], "Net Worth": [float(x)]}) for x in range(1001)])
        for percentiles, labels in (
            ((10, 50, 90), ["p10-p90", "p50 (median)"]),
            ((2.5, 50, 97.5), ["p2.5-p97.5", "p50 (median)"]),
            ((2, 2.5), ["p2-p2.5", "p2.5"]),  # no median was asked for
        ):
            with self.subTest(percentiles=percentiles):
                ax = study.fan_chart("Net Worth", percentiles)
                self.assertEqual([text.get_text() for text in ax.get_legend().get_texts()], labels)
                plt.close(ax.figure)

    def test_success_rate(self):
        result = MonteCarlo(_build_trial, n=25, seed=3, workers=1).run()
        # Interest is floored at zero, so the bank balance never drops below its opening value.
        rate = result.success_rate(lambda row: row["Bank Balance"] >= 10000)
        self.assertEqual(rate, 1.0)
        rate_impossible = result.success_rate(lambda row: row["Bank Balance"] < 0)
        self.assertEqual(rate_impossible, 0.0)

    def test_unknown_column_raises(self):
        result = MonteCarlo(_build_trial, n=3, seed=1, workers=1).run()
        with self.assertRaises(KeyError):
            result.percentiles("Not A Column")

    def test_picklability_detection(self):
        self.assertTrue(MonteCarlo(_build_trial, n=1)._factory_is_picklable())
        self.assertFalse(MonteCarlo(lambda seed: _build_trial(seed), n=1)._factory_is_picklable())

    def test_a_pool_failure_warns_and_runs_the_trials_here(self):
        expected = MonteCarlo(_build_trial, n=2, seed=8, workers=1).run()
        with self.assertWarnsRegex(
            RuntimeWarning, "worker processes failed .*RuntimeError.*the 2 trials in this process"
        ):
            result = MonteCarlo(_FailsInAWorker(), n=2, seed=8, workers=2).run()
        for got, want in zip(result.frames, expected.frames, strict=True):
            self.assertTrue(got.equals(want))

    def test_invalid_n(self):
        with self.assertRaises(ValueError):
            MonteCarlo(_build_trial, n=0)


if __name__ == "__main__":
    unittest.main()
