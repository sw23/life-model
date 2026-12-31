# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A life policy's premium is a bill when the household's waterfall can pay it, and missed when it cannot: money that a
withdrawal floor protects, or that is a spouse's who pays separately, pays none of it, so it does not become debt."""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..account.fixed_income import FixedIncomeHolding
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def cd(person, balance, *, reserve=False, rate_pct=0.0, months=0):
    terms = {"rate_pct": rate_pct, "maturity": "2040-06", "early_withdrawal_penalty_months": months}
    return FixedIncomeHolding(person, kind="cd", face=balance, reserve=reserve, **terms)


def fund(person, balance, **kwargs):
    return BrokerageAccount(person, company="Broker", balance=balance, growth_pct=0, dividend_yield_pct=0, **kwargs)


class TestPremiumGoesByWhatCanBeDrawn(unittest.TestCase):
    """Sam, 65, has an empty bank account and a term policy of 600 a year."""

    def person(self, name, bank=0.0):
        person = Person(self.family, name, 65, 60, Spending(self.model, base_annual=0))
        BankAccount(person, company=f"{name} Bank", balance=bank, interest_pct=0)
        return person

    def household(self, *, config=None, **family):
        options = {} if config is None else {"config": config}
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", **options)
        self.family = Family(self.model, **family)
        self.sam = self.person("Sam")

    def premium(self, *, paid: bool, **terms) -> None:
        policy = LifeInsurance(self.sam, LifeInsuranceType.TERM, 500000, 50, term_years=20, **terms)
        self.model.run()
        self.assertEqual((policy.total_premiums_paid, policy.consecutive_missed_payments), (600, 0) if paid else (0, 1))
        self.assertEqual(self.sam.debt, 0)

    def test_a_floor_keeps_the_money(self):
        """80,000 in one source and a floor under it: the premium is paid from what is above the floor."""
        sources = {
            "fixed_income": cd,
            "taxable": fund,
            "tax_deferred": lambda person, balance: TraditionalIRA(person, balance=balance, growth_pct=0),
            "roth": lambda person, balance: RothIRA(person, balance=balance, growth_pct=0),
            "reserve": lambda person, balance: cd(person, balance, reserve=True),
        }
        for source, add in sources.items():
            for floor, paid in ((80000, False), (79500, False), (79000, True), (0, True)):
                with self.subTest(source=source, floor=floor):
                    self.household(withdrawal_floors={source: floor})
                    add(self.sam, 80000)
                    self.premium(paid=paid)

    def test_what_an_early_redemption_forfeits(self):
        """A CD at 4% forfeits three months of interest, 1%, when it is cashed early: one of 605 brings 598.95, not the
        premium; one of 610 brings 603.90."""
        for balance, paid in ((605, False), (610, True)):
            with self.subTest(balance=balance):
                self.household()
                cd(self.sam, balance, rate_pct=4, months=3)
                self.premium(paid=paid)

    def test_a_floor_shared_with_another_member(self):
        """Sam and Lee, not married, hold 50,000 each; of a floor of 99,000 half is held against each one's: 500 of Sam's
        can be drawn. With a floor of 98,000 it is 1,000."""
        for floor, paid in ((99000, False), (98000, True)):
            with self.subTest(floor=floor):
                self.household(withdrawal_floors={"fixed_income": floor})
                cd(self.sam, 50000)
                cd(self.person("Lee"), 50000)
                self.premium(paid=paid)

    def test_a_spouses_money(self):
        """Lee's money pays Sam's premium when they pool it, and when it is in a joint account; not when they pay separately."""
        for shared, joint, paid in ((True, False, True), (False, False, False), (False, True, True)):
            with self.subTest(shared_waterfall=shared, joint=joint):
                self.household(shared_waterfall=shared)
                lee = self.person("Lee")
                fund(lee, 80000, joint_owner=self.sam if joint else None)
                self.sam.get_married(lee, log_event=False)
                self.premium(paid=paid)

    def test_a_premium_in_another_currency(self):
        """500 USD in the bank is 625 CAD: enough for a premium of 600 CAD, not for one of 600 USD."""
        for currency, paid in (("CAD", True), ("USD", False)):
            with self.subTest(currency=currency):
                config = FinancialConfig()
                fx = {"pairs": {"USD/CAD": {"rate": 1.25}}}
                config.apply_scenario("two currencies", {"economy": {"currencies": {"CAD": {}}, "fx": fx}})
                self.household(config=config)
                self.sam.bank_accounts[0].balance = 500
                self.premium(paid=paid, currency=currency)


if __name__ == "__main__":
    unittest.main()
