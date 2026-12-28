# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A specified service business (``sstb``) on whole simulations: its owner's qualified business income deduction
phases out with taxable income, and each business on a return is counted by its own kind.

Dollar assertions read the packaged 2026 values: the deduction's range starts at $201,750 of taxable income for a single
filer ($403,500 joint) and is $75,000 ($150,000) wide.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit

THRESHOLD_SINGLE, RANGE_SINGLE = 201750, 75000


def _owner(family, name, *businesses, **pay):
    """A 45-year-old with one business per ``(net profit, sstb)``."""
    person = Person(family, name, age=45, retirement_age=67, spending=Spending(family.model, 0))
    BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0)
    for index, (profit, sstb) in enumerate(businesses):
        Job(
            person,
            company=f"Example Business {index + 1}",
            role="Owner",
            salary=Salary(family.model, base_annual=max(profit, 0)),
            pay=BusinessProfit(sstb=sstb, expenses_annual=max(-profit, 0), **pay),
        )
    return person


def _single(*businesses, **pay):
    model = LifeModel(start_year=2026, end_year=2026, checks="strict")
    _owner(Family(model), "Sam", *businesses, **pay)
    model.step_year()
    assert check_model(model) == []
    return model.tax_returns[2026]


def _applicable(r):
    """How far through the range the return is, from its taxable income before the deduction."""
    return (r.taxable_income + r.qbi_deduction - THRESHOLD_SINGLE) / RANGE_SINGLE


class TestServiceBusinessDeduction(unittest.TestCase):
    def test_below_the_range_the_flag_changes_nothing(self):
        service, other = _single((150000, True)), _single((150000, False))
        self.assertGreater(service.qbi_deduction, 20000)
        self.assertEqual(service.qbi_deduction, other.qbi_deduction)
        self.assertEqual(service.total_tax, other.total_tax)

    def test_inside_the_range_the_income_and_the_deduction_both_shrink(self):
        service, other = _single((260000, True)), _single((260000, False))
        share = 1 - _applicable(other)
        self.assertTrue(0.1 < share < 0.9)
        self.assertAlmostEqual(other.qbi_deduction, 0.2 * other.qualified_business_income * share, places=2)
        self.assertAlmostEqual(service.qualified_business_income, other.qualified_business_income * share, places=2)
        self.assertAlmostEqual(service.qbi_deduction, other.qbi_deduction * share, places=2)
        self.assertGreater(service.total_tax, other.total_tax)

    def test_above_the_range_a_service_business_gets_no_minimum_deduction(self):
        self.assertEqual(_single((400000, False)).qbi_deduction, 400)
        service = _single((400000, True))
        self.assertAlmostEqual(service.qbi_deduction, 0)
        self.assertAlmostEqual(service.qualified_business_income, 0, places=6)

    def test_two_businesses_share_the_self_employment_tax_deduction_by_profit(self):
        both, other = _single((195000, True), (65000, False)), _single((260000, False))
        applicable = _applicable(other)
        # Three quarters of the income, after its share of the deduction, is the service business's.
        counted = other.qualified_business_income * (1 - 0.75 * applicable)
        self.assertAlmostEqual(both.qualified_business_income, counted, places=2)
        self.assertAlmostEqual(both.qbi_deduction, 0.2 * counted * (1 - applicable), places=2)

    def test_a_plan_contribution_reduces_the_business_that_made_it(self):
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        sam = _owner(Family(model), "Sam", (100000, False))
        sep = TraditionalIRA(sam, balance=0, growth_pct=0)
        Job(
            sam,
            company="Example Practice",
            role="Owner",
            salary=Salary(model, base_annual=200000),
            pay=BusinessProfit(sstb=True, sep_account=sep, plan_contribution_percent=10),
        )
        model.step_year()
        r = model.tax_returns[2026]
        se_deduction = r.self_employment_tax_deduction
        applicable = _applicable(r)
        self.assertTrue(0.1 < applicable < 0.9)
        self.assertGreater(sep.balance, 10000)
        service = 200000 - se_deduction * 2 / 3 - sep.balance
        counted = 100000 - se_deduction / 3 + service * (1 - applicable)
        self.assertAlmostEqual(r.qualified_business_income, counted, places=2)

    def test_a_loss_in_a_service_business_above_the_range_does_not_count(self):
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        sam = _owner(Family(model), "Sam", (100000, False), (-60000, True))
        Job(sam, company="Example Analytics", role="Analyst", salary=Salary(model, base_annual=500000))
        model.step_year()
        r = model.tax_returns[2026]
        self.assertAlmostEqual(r.business_income, 40000)
        # All of the self-employment tax deduction belongs to the business with the profit.
        self.assertAlmostEqual(r.qualified_business_income, 100000 - r.self_employment_tax_deduction, places=2)
        self.assertEqual(r.qbi_deduction, 400)

    def test_each_spouse_is_counted_by_their_own_business(self):
        def joint(first, second):
            model = LifeModel(start_year=2026, end_year=2026, checks="strict")
            family = Family(model)
            _owner(family, "Sam", (300000, first)).get_married(_owner(family, "Kim", (250000, second)))
            model.step_year()
            self.assertEqual(check_model(model), [])
            return model.tax_returns[2026]

        neither, sam, kim, both = joint(False, False), joint(True, False), joint(False, True), joint(True, True)
        for one, other in ((neither, sam), (neither, kim), (sam, both), (kim, both)):
            self.assertGreater(one.qbi_deduction, other.qbi_deduction)
        # The two businesses' shares add up to the whole.
        self.assertAlmostEqual(
            neither.qbi_deduction - both.qbi_deduction,
            (neither.qbi_deduction - sam.qbi_deduction) + (neither.qbi_deduction - kim.qbi_deduction),
            places=2,
        )


if __name__ == "__main__":
    unittest.main()
