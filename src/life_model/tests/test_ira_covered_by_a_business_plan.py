# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The owner of a business whose SEP or solo 401(k) takes its contribution with December's payment is covered by a plan all
year (IRC §219(g)(5); Pub. 590-A, "For Which Year(s) Are You Covered?": a contribution allocated for the year), so an estimate of the
year's income made before December does not count on an IRA deduction that the return refuses.

2026: 7,500; a covered single person's deduction is phased out from 81,000 to 91,000."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.household import active_participant
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


class TestABusinessPlan(unittest.TestCase):
    def owner(self, percent, *, solo=False, profit=120_000, end=None) -> Person:
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        alex = Person(Family(self.model), "Alex", 40, 70, Spending(self.model, 0), state="TX")
        BankAccount(alex, company="Bank", balance=100_000, interest_pct=0)
        sep = None if solo else TraditionalIRA(alex, growth_pct=0)
        pay = BusinessProfit(sep_account=sep, plan_contribution_percent=0 if solo else percent)
        salary = Salary(self.model, base_annual=profit, raise_pct=0)
        job = Job(alex, company="Self", role="Owner", salary=salary, pay=pay, end_year=end)
        if solo:
            Job401kAccount(job, pretax_contrib_pct=percent)
        self.ira = TraditionalIRA(alex, growth_pct=0)
        self.ira.contribute(7_500)

        def ask():
            self.covered = active_participant(alex)
            self.estimate = PaymentUnit.for_member(alex).coordinator.filing_unit("US").state.annual_agi()

        LifeEvents(self.model, [LifeEvent(2026, "a question in June", ask, month=6)])
        self.model.run()
        return alex

    def test_the_estimate_leaves_out_the_deduction(self):
        for solo in (False, True):
            with self.subTest(solo=solo):
                self.owner(10, solo=solo)
                self.assertTrue(self.covered)
                self.assertAlmostEqual(self.estimate, 120_000)
                self.assertAlmostEqual(self.ira.nondeductible_basis, 7_500)

    def test_a_plan_that_will_take_nothing(self):
        for name, terms in (
            ("no rate", {"percent": 0}),
            ("no profit", {"percent": 10, "profit": 0}),
            ("a business that ends before December", {"percent": 10, "end": "2026-11"}),
        ):
            with self.subTest(name):
                self.owner(**terms)
                self.assertFalse(self.covered)

    def test_without_a_plan_s_contribution_the_ira_is_deducted(self):
        self.owner(0)
        self.assertAlmostEqual(self.estimate, 120_000 - 7_500)


if __name__ == "__main__":
    unittest.main()
