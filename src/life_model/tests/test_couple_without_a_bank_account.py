# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple who pool their money and hold it as cash pay from it, and are paid refunds into it, in an order that does not
depend on which of them was built first: as with bank accounts that pay no interest, which go by the owner's name."""

import unittest

from ..account.bank import BankAccount
from ..charity.donation import Donation
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import FlatWithholding
from ..dependents.child import Child
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary


class TestCoupleWithoutABankAccount(unittest.TestCase):
    """Kim and Lee have 30,000 each and spend 20,000 each a year; Lee earns 60,000."""

    def couple(self, first: str, banked: bool, *, pay: float = 60000, withheld_pct=None, config=None):
        options = {} if config is None else {"config": config()}
        model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict", **options)
        family, people = Family(model), {}
        for name in sorted(("Kim", "Lee"), key=lambda name: name != first):
            people[name] = person = Person(family, name, 40, 65, Spending(model, base_annual=20000), state="TX")
            if banked:
                BankAccount(person, company="Bank", balance=30000, interest_pct=0)
            else:
                person.cash = 30000.0
        people["Kim"].get_married(people["Lee"], log_event=False)
        withholding = None if withheld_pct is None else FlatWithholding(pct=withheld_pct)
        payroll = PayrollDeductions(withholding=withholding)
        Job(people["Lee"], company="Example Co", salary=Salary(model, base_annual=pay), payroll=payroll)
        return model, people["Kim"], people["Lee"]

    def each(self, add, **household) -> list:
        """What each has at the end, and what ``add(kim, lee)`` reads then: the same whoever is built first, in cash or in
        bank accounts."""
        results = []
        for banked in (True, False):
            for first in ("Kim", "Lee"):
                model, kim, lee = self.couple(first, banked, **household)
                read = add(kim, lee)
                frame = model.run().model_frame
                money = [round(person.cash + person.bank_account_balance, 2) for person in (kim, lee)]
                results.append([*money, round(float(frame["Net Worth"].iloc[-1]), 2), round(read(), 2)])
        for result in results[1:]:
            self.assertEqual(result, results[0])
        return results[0]

    def test_a_gift(self):
        def add(kim, lee):
            gift = Donation(kim, "Example Charity", 5000)
            return lambda: gift.stat_total_donated

        *_, net_worth, given = self.each(add)
        self.assertEqual((net_worth, given), (93346, 5000))

    def test_a_roth_plan(self):
        def add(kim, lee):
            roth = RothIRA(kim, balance=0, growth_pct=0)
            kim.add_contribution_plan(ContributionPlan(account=roth, amount_annual=6000))
            return lambda: roth.balance

        *_, saved = self.each(add)
        self.assertEqual(saved, 3500)

    def test_a_refund_of_tax_withheld(self):
        def add(kim, lee):
            gift = Donation(kim, "Example Charity", 5000)
            return lambda: gift.stat_total_donated

        self.each(add, withheld_pct=30)

    def test_refundable_credits_with_the_december_tax(self):
        """Pay of 20,000 and three children: the credits are more than the tax, and what is over is paid out."""

        def add(kim, lee):
            for child in ("Ann", "Ben", "Cal"):
                Child(kim, child, 2020)
            return lambda: 0.0

        self.each(add, pay=20000)

    def test_with_two_currencies(self):
        def config():
            made = FinancialConfig()
            fx = {"pairs": {"USD/CAD": {"rate": 1.25}}, "cost_pct": 1}
            made.apply_scenario("two currencies", {"economy": {"currencies": {"CAD": {}}, "fx": fx}})
            return made

        def add(kim, lee):
            for child in ("Ann", "Ben", "Cal"):
                Child(kim, child, 2020)
            gift = Donation(kim, "Example Charity", 5000)
            return lambda: gift.stat_total_donated

        self.each(add, pay=20000, config=config)


if __name__ == "__main__":
    unittest.main()
