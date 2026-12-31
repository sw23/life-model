# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Somebody without a bank account holds their money as cash, and it pays their bills and taxes: nothing more is drawn from
their accounts than those need, and nothing is borrowed while there is cash."""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary


def household(years: int = 2, **config):
    model = LifeModel(start_year=2026, end_year=2025 + years, checks="strict", **config)
    return model, Family(model)


def person(family: Family, name: str = "Sam", *, age: int = 65, spending: float = 48000, **details) -> Person:
    budget = Spending(family.model, base_annual=spending)
    return Person(family, name, age=age, retirement_age=details.pop("retirement_age", 60), spending=budget, **details)


def borrowed(model: LifeModel) -> list:
    return [event for event in model.event_log.list if event.kind is EventKind.SHORTFALL_DEBT]


class TestBillsWithoutABankAccount(unittest.TestCase):
    def test_an_ira_pays_only_the_bills_and_the_tax(self):
        model, family = household()
        sam = person(family)
        ira = TraditionalIRA(sam, balance=500000, growth_pct=0)
        result = model.run()
        taxes = sum(one.total_tax for one in result.tax_returns.values())
        self.assertGreater(taxes, 0)
        self.assertEqual(borrowed(model), [])
        self.assertAlmostEqual(ira.balance, 500000 - 2 * 48000 - taxes, delta=0.05)
        self.assertAlmostEqual(sam.cash, 0, delta=0.05)

    def test_the_same_as_with_an_empty_bank_account_that_pays_no_interest(self):
        frames = []
        for banked in (False, True):
            model, family = household(years=4)
            sam = person(family, age=50, retirement_age=52)
            if banked:
                BankAccount(sam, balance=0, interest_pct=0)
            Job(sam, company="Example Co", role="Clerk", salary=Salary(model, base_annual=70000))
            lots = [Lot(value=60000, cost_basis=20000, acquired=2010)]
            BrokerageAccount(sam, company="Example Brokerage", lots=lots, growth_pct=0, dividend_yield_pct=0)
            TraditionalIRA(sam, balance=300000, growth_pct=0)
            frames.append(model.run().model_frame)
            self.assertEqual(borrowed(model), [])
        for column in ("Net Worth", "Taxes", "Debt", "Brokerage Balance"):
            for without, banked in zip(frames[0][column], frames[1][column], strict=True):
                self.assertAlmostEqual(without, banked, places=2, msg=column)

    def test_the_cash_of_one_spouse_pays_the_bills_of_both(self):
        """The spouse who has the retirement account has no bank account; the other's holds next to nothing."""
        model, family = household()
        sam, robin = person(family, spending=30000), person(family, "Robin", spending=30000)
        sam.get_married(robin)
        bank = BankAccount(robin, balance=100, interest_pct=0)
        ira = TraditionalIRA(sam, balance=500000, growth_pct=0)
        result = model.run()
        taxes = sum(one.total_tax for one in result.tax_returns.values())
        self.assertEqual(borrowed(model), [])
        self.assertAlmostEqual(ira.balance, 500000 + 100 - 2 * 60000 - taxes, delta=0.05)
        self.assertAlmostEqual(sam.cash + bank.balance, 0, delta=0.05)

    def test_cash_left_after_the_bills_stays_cash(self):
        model, family = household(years=1)
        sam = person(family, age=40, spending=24000, retirement_age=65)
        Job(sam, company="Example Co", role="Clerk", salary=Salary(model, base_annual=60000))
        result = model.run()
        (filed,) = result.tax_returns.values()
        self.assertAlmostEqual(sam.cash, 60000 - 24000 - filed.total_tax, delta=0.02)
        self.assertEqual(borrowed(model), [])

    def test_what_cash_does_not_cover_is_borrowed(self):
        model, family = household(years=1)
        sam = person(family, spending=12000)
        sam.cash = 5000
        model.run()
        self.assertEqual(sam.cash, 0)
        self.assertGreater(sam.debt, 7000)

    def test_with_two_currencies(self):
        """The cash is in the person's currency, and pays a bill in another at the month's rate."""
        config = FinancialConfig()
        pairs = {"pairs": {"USD/CAD": {"rate": 1.25}}}
        config.apply_scenario("two currencies", {"economy": {"currencies": {"CAD": {}}, "fx": pairs}})
        model, family = household(years=1, config=config)
        budget = Spending(model, base_annual=60000, currency="CAD")
        sam = Person(family, "Sam", age=65, retirement_age=60, spending=budget)
        ira = TraditionalIRA(sam, balance=500000, growth_pct=0)
        result = model.run()
        (filed,) = result.tax_returns.values()
        self.assertEqual(borrowed(model), [])
        self.assertAlmostEqual(ira.balance, 500000 - 60000 / 1.25 - filed.total_tax, delta=0.05)


if __name__ == "__main__":
    unittest.main()
