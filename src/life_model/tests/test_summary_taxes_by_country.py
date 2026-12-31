# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The taxes of a run summary and of ``compare``: the U.S. ``Taxes`` column for a U.S. household, the neutral columns
(``Income Tax`` and ``Payroll Contributions``) for a frame that has them, and never 0 for a column that is not there."""

import unittest
import warnings

import pandas as pd

from .. import api
from ..results import RunResult
from .ontario_households import ontario, quiet_run, us_citizen
from .test_cli import CliTestCase, invoke, invoke_json

RAISE = "people[pat].jobs[job].salary_annual=150000"


def _compare(spec, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return api.compare(spec, **kwargs)


class TestSummaryTaxes(unittest.TestCase):
    def test_a_canadian_summary_has_its_tax_columns(self):
        result = quiet_run(ontario())
        summary = api.summarize(result)
        frame = result.model_frame
        for column in ("Income Tax", "Payroll Contributions"):
            self.assertGreater(summary["totals"][column], 0)
            self.assertAlmostEqual(summary["totals"][column], frame[column].sum(), places=6)
            self.assertEqual([row[column] for row in summary["yearly"]], [round(v, 2) for v in frame[column]])
        self.assertNotIn("Taxes", summary["totals"])
        self.assertAlmostEqual(
            api.total_taxes(summary), frame["Income Tax"].sum() + frame["Payroll Contributions"].sum(), places=6
        )

    def test_taxes_in_two_countries_leave_out_the_us_part_column(self):
        # The U.S. ``Taxes`` column is only the U.S. return's; the neutral columns count both countries'.
        result = quiet_run(us_citizen())
        summary = api.summarize(result)
        self.assertIn("Taxes", result.model_frame)
        self.assertNotIn("Taxes", summary["totals"])
        self.assertNotIn("Taxes", summary["yearly"][0])
        self.assertAlmostEqual(summary["totals"]["Income Tax"], result.model_frame["Income Tax"].sum(), places=6)

    def test_a_us_summary_keeps_its_taxes_column(self):
        summary = api.summarize(quiet_run(api.example_spec("single_renter"), years=2, seed=1))
        self.assertEqual(list(summary["totals"]), ["Income", "Taxes", "Spending", "Housing", "Interest Paid"])
        self.assertEqual(api.total_taxes(summary), summary["totals"]["Taxes"])

    def test_a_missing_column_is_not_zero(self):
        result = RunResult(model_frame=pd.DataFrame({"Year": [2026], "Income": [10.0], "Net Worth": [5.0]}))
        summary = api.summarize(result)
        self.assertNotIn("Taxes", summary["totals"])
        self.assertIsNone(api.total_taxes(summary))


class TestCompareTaxes(unittest.TestCase):
    def test_a_canadian_raise_costs_tax(self):
        comparison = _compare(ontario(), sets=[RAISE])

        def total(result):
            return float((result.model_frame["Income Tax"] + result.model_frame["Payroll Contributions"]).sum())

        expected = total(comparison.changed) - total(comparison.base)
        self.assertGreater(expected, 30_000)
        self.assertAlmostEqual(comparison.deltas["total_taxes"], expected, places=6)

    def test_a_balance_column_of_one_run_only_is_not_a_change(self):
        # A Canadian-dollar account makes the U.S. household's frame write the neutral columns: the 401(k) it already
        # had is not new money in ``Tax-Deferred Balance``.
        spec = api.example_spec("married_homeowners")
        change = {
            "people": {
                "john": {
                    "accounts+": [
                        {"kind": "bank", "id": "cad", "company": "CA Example Bank", "balance": 100, "currency": "CAD"}
                    ]
                }
            },
            "economy": {
                "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}},
                "currencies": {"CAD": {"inflation_pct": 2}},
            },
        }
        comparison = _compare(spec, change=change, years=2, seed=1)
        self.assertIn("Tax-Deferred Balance", comparison.changed.model_frame)
        self.assertNotIn("Tax-Deferred Balance", comparison.deltas["final_balances"])
        self.assertIn("401k Balance", comparison.deltas["final_balances"])
        self.assertLess(abs(comparison.deltas["total_taxes"]), 50)


class TestCommandLineTaxes(CliTestCase):
    def test_run_and_compare_print_the_taxes(self):
        spec = str(self.write_spec(ontario()))
        code, text, _ = invoke("run", spec)
        self.assertEqual(code, 0)
        self.assertIn("Income Tax  Payroll Contributions", text.splitlines()[0])
        self.assertIn("income tax CA$", text)
        _, payload = invoke_json("compare", spec, "--set", RAISE)
        code, text, _ = invoke("compare", spec, "--set", RAISE)
        self.assertEqual(code, 0)
        line = next(line for line in text.splitlines() if line.startswith("total taxes"))
        self.assertNotIn("CA$0", line)
        self.assertIn(f"+CA${payload['deltas']['total_taxes']:,.0f}", line)


if __name__ == "__main__":
    unittest.main()
