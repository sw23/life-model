# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A return reads the income ledger dozens of times: what it sees of the entries is figured once for as long as they stay the same
(:meth:`~life_model.tax.income.IncomeLedger.steady_view`), and the figures are those of asking every time."""

import unittest
from contextlib import nullcontext
from unittest.mock import patch

import yaml

from ..api import build
from ..countries.us.cross_border import USIncomeView
from ..countries.us.income_rules import set_taxable_social_security
from ..tax.income import IncomeEntry, IncomeLedger, IncomeType
from .test_ca_us_citizen_december_sale import citizen, fund


class CountingView:
    def __init__(self):
        self.asked = 0

    def keeps(self, entry) -> bool:
        return True

    def __call__(self, entries):
        self.asked += 1
        return list(entries)


class TestSteadyView(unittest.TestCase):
    def ledger(self) -> IncomeLedger:
        ledger = IncomeLedger()
        ledger.view = CountingView()
        ledger.add(IncomeType.WAGES, 1000.0)
        ledger.add_social_security(500.0)
        return ledger

    def amounts(self, ledger) -> "list[float]":
        return [entry.amount for entry in ledger.legacy_entries()]

    def test_it_is_asked_again_only_after_a_change(self):
        ledger = self.ledger()
        with ledger.steady_view():
            self.assertEqual([self.amounts(ledger) for _ in range(3)], [[1000, 0]] * 3)
            self.assertEqual(ledger.view.asked, 1)
            set_taxable_social_security(ledger, 200.0)
            self.assertEqual(self.amounts(ledger), [1000, 200])
            ledger.entries[0].amount = 900.0
            self.assertEqual(self.amounts(ledger), [900, 200])
            ledger.entries[0] = IncomeEntry(IncomeType.INTEREST, 900.0)
            self.assertEqual(ledger.legacy_entries()[0].income_type, IncomeType.INTEREST)
            before = ledger.snapshot()
            ledger.add(IncomeType.INTEREST, 50.0)
            self.assertEqual(self.amounts(ledger), [900, 200, 50])
            ledger.restore(before)
            self.assertEqual(self.amounts(ledger), [900, 200])
            asked = ledger.view.asked
        for _ in range(2):
            ledger.legacy_entries()
        self.assertEqual(ledger.view.asked, asked + 2)

    def test_what_a_reader_does_to_the_list_stays_with_them(self):
        ledger = self.ledger()
        with ledger.steady_view():
            ledger.legacy_entries().clear()
            self.assertEqual(self.amounts(ledger), [1000, 0])


class TestAHouseholdAcrossTheBorder(unittest.TestCase):
    def ran(self) -> tuple:
        """Every movement and every return's total of a run, and how often the U.S. view was asked."""
        lots = [
            {"value": 300000, "cost_basis": 100000, "acquired_year": 2015},
            {"value": 100000, "cost_basis": 140000, "acquired_year": 2020},
        ]
        rrsp = {"kind": "rrsp", "country": "CA", "id": "rrsp", "balance": 100000, "opening_room": 0, "growth_pct": 5}
        model = build(
            yaml.safe_dump(citizen(fund(0, 0, lots=lots, growth_pct=5), rrsp, end=2028)), seed=1, checks="strict"
        )
        asked, view = [], USIncomeView.__call__
        with patch.object(USIncomeView, "__call__", lambda self, entries: asked.append(1) or view(self, entries)):
            model.run()
        moved = [(e.year, e.month, e.kind, e.amount, e.currency) for e in model.ledger.entries]
        return moved, [result.total for result in model.tax_returns.results.values()], len(asked)

    def test_the_figures_are_the_same_to_the_last_digit(self):
        moved, totals, asked = self.ran()
        with patch.object(IncomeLedger, "steady_view", lambda self: nullcontext()):
            each_time = self.ran()
        self.assertEqual((moved, totals), each_time[:2])
        self.assertLess(asked * 5, each_time[2])


if __name__ == "__main__":
    unittest.main()
