# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Roth contributions over the income limit that come out in two distributions, with a conversion to the same Roth IRA in
between: a withdrawal in the year left too little in it for all of them before the conversion that fills a bracket.

Each distribution brings its own net income. The one of the second is figured up to "immediately prior to the removal of the
contribution" (Treas. Reg. §1.408-11(b)(3)), with the conversion in the adjusted opening balance ((b)(1)) and the first
distribution in the adjusted closing balance ((b)(2))."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_roth_iras
from ..countries.us.policies import RothConversionPolicy
from ..countries.us.tax.returned_contributions import (
    EXCESS_ROTH_OVER_COMPENSATION,
    EXCESS_ROTH_OVER_MAGI,
    RETURNED_INCOME,
)
from ..invariants import check_model
from ..ledger import FlowKind
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary

#: The tops of two brackets of 2026 for a single person (the packaged ``tax_years`` table).
TOPS = {10: 12_400, 24: 201_775}


class TestReturnedBeforeAndAfterAConversion(unittest.TestCase):
    def run_household(self, withdrawn, *, wages=200_000, traditional=0, growth_pct=8, bracket=24, **plan):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        alex = Person(Family(self.model), "Alex", 45, 95, Spending(self.model, 0), state="TX")
        BankAccount(alex, company="Bank", balance=600_000, interest_pct=0)
        Job(alex, company="Acme", role="Clerk", salary=Salary(self.model, base_annual=wages, raise_pct=0))
        ira = TraditionalIRA(alex, balance=400_000, growth_pct=0)
        roth = RothIRA(alex, growth_pct=growth_pct)
        alex.add_contribution_plan(ContributionPlan(roth, **{"amount_annual": "max", **plan}))
        if traditional:
            ira.contribute(traditional)
        LifeEvents(
            self.model, [LifeEvent(2026, "withdrawal", lambda: withdraw_from_roth_iras(alex, withdrawn), month=10)]
        )
        alex.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=bracket)
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        (self.filed,) = self.model.tax_returns.for_year(2026)
        self.converted = self.total(lambda e: "Roth conversion" in (e.cause or ""))

    def total(self, which) -> float:
        return sum(entry.amount for entry in self.model.ledger.entries if which(entry))

    def amounts(self, *causes) -> "list[float]":
        return [entry.amount for entry in self.model.ledger.entries if entry.cause in causes]

    def test_what_is_taxed_is_what_came_out(self):
        for withdrawn in (100, 200, 1_000, 3_000):
            with self.subTest(withdrawn=withdrawn):
                self.run_household(withdrawn)
                returned = self.amounts(EXCESS_ROTH_OVER_MAGI)
                self.assertEqual(len(returned), 2)
                self.assertAlmostEqual(sum(returned), 7_500)
                net_income = self.amounts(RETURNED_INCOME)
                self.assertTrue(all(amount > 0 for amount in net_income))
                self.assertAlmostEqual(self.filed.agi - 200_000 - self.converted, sum(net_income))
                self.assertAlmostEqual(self.filed.taxable_ordinary_income, TOPS[24], delta=1)

    def test_each_distribution_s_net_income(self):
        # One contribution of 7,500 in January and 1,000 withdrawn in October. The first distribution empties the Roth IRA.
        self.run_household(1_000, months=1)
        first, second = self.amounts(EXCESS_ROTH_OVER_MAGI)
        earned = self.total(lambda e: e.kind == FlowKind.GROWTH.value and "Roth" in (e.to_account or ""))
        self.assertAlmostEqual(first * (1 + earned / 7_500), 7_500 + earned - 1_000)
        self.assertAlmostEqual(second, 7_500 - first)
        expected = [first * earned / 7_500, second * earned / (7_500 + self.converted)]
        for amount, by_the_regulation in zip(self.amounts(RETURNED_INCOME), expected, strict=True):
            self.assertAlmostEqual(amount, by_the_regulation)

    def test_over_the_compensation(self):
        # 3,000 of pay, 2,000 of it put in the traditional IRA, leave 1,000 of the 3,000 in the Roth IRA (IRC §408A(c)(2)).
        # 2,500 withdrawn leaves less than the other 2,000 there before the conversion.
        self.run_household(
            2_500, wages=3_000, traditional=2_000, amount_annual=3_000, months=1, growth_pct=40, bracket=10
        )
        returned = self.amounts(EXCESS_ROTH_OVER_COMPENSATION)
        self.assertEqual(len(returned), 2)
        self.assertAlmostEqual(sum(returned), 2_000)
        self.assertGreater(self.amounts(RETURNED_INCOME)[1], 5)
        self.assertAlmostEqual(self.filed.taxable_ordinary_income, TOPS[10], delta=1)


if __name__ == "__main__":
    unittest.main()
