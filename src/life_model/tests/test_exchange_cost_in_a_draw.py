# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A bill or a tax paid from a bank account in another currency costs the exchange spread (``economy.fx.cost_pct``) too, so a
draw that has to pay it raises that much more: nothing is borrowed while there is something left to sell."""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.fixed_income import FixedIncomeHolding
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def fund(person, value=900000, cost=300000):
    lots = [Lot(value=value, cost_basis=cost, acquired=2010)]
    return BrokerageAccount(person, company="Example Brokerage", lots=lots, growth_pct=0, dividend_yield_pct=0)


SOURCES = {
    "brokerage": fund,
    "traditional IRA": lambda person: TraditionalIRA(person, balance=900000, growth_pct=0),
    "Roth IRA": lambda person: RothIRA(person, balance=900000, growth_pct=0),
    "bond fund": lambda person: FixedIncomeHolding(
        person, kind="bond_fund", face=900000, cost_basis=500000, rate_pct=0, growth_pct=0, reserve=False
    ),
    "reserve bond fund": lambda person: FixedIncomeHolding(
        person, kind="bond_fund", face=900000, cost_basis=500000, rate_pct=0, growth_pct=0, reserve=True
    ),
}


class TestTheExchangeCostInADraw(unittest.TestCase):
    """Sam lives in Texas and spends U.S. dollars, and banks in Canadian ones (1.25 a dollar)."""

    def household(self, source, *, years=2, age=65, spending=150000, cost=0.02, floors=None):
        config = FinancialConfig()
        fx = {"cost_pct": 100 * cost, "pairs": {"USD/CAD": {"rate": 1.25}}}
        config.apply_scenario("a spread", {"economy": {"currencies": {"CAD": {}}, "fx": fx}})
        model = LifeModel(start_year=2026, end_year=2025 + years, checks="strict", config=config)
        budget = Spending(model, base_annual=spending)
        sam = Person(
            Family(model, withdrawal_floors=floors), "Sam", age=age, retirement_age=50, spending=budget, state="TX"
        )
        bank = BankAccount(sam, balance=0, interest_pct=0, currency="CAD")
        account = source(sam)
        return model, bank, account

    def check(self, model, bank, start, end, bills, cost):
        """Everything sold crossed into Canadian dollars and back, each time at the ``cost``."""
        self.assertEqual([(e.month, e.amount) for e in model.event_log.list if e.kind is EventKind.SHORTFALL_DEBT], [])
        self.assertLess(bank.balance, 0.10)
        self.assertAlmostEqual(start - end, bills / (1 - cost) ** 2, delta=0.10)

    def test_each_source(self):
        for cost in (0.02, 0):
            for name, source in SOURCES.items():
                with self.subTest(name, cost=cost):
                    model, bank, account = self.household(source, cost=cost)
                    result = model.run()
                    taxes = sum(one.total_tax for one in result.tax_returns.values())
                    if name != "Roth IRA":
                        self.assertGreater(taxes, 500)
                    self.check(model, bank, 900000, account.balance, 2 * 150000 + taxes, cost)

    def test_a_floor_is_kept(self):
        for name in ("brokerage", "traditional IRA", "bond fund"):
            with self.subTest(name):
                source = {"brokerage": "brokerage", "traditional IRA": "pretax", "bond fund": "fixed_income"}[name]
                model, _, account = self.household(SOURCES[name], floors={source: 800000})
                model.run()
                self.assertAlmostEqual(account.balance, 800000, delta=0.02)

    def test_a_bank_account_in_each_currency(self):
        """The money sold arrives in the first bank account, in dollars, and pays with no cost; the Canadian one is spent
        after it, at a cost."""
        model, bank, _ = self.household(fund, years=1)
        (sam,) = [one for one in model.agents if isinstance(one, Person)]
        own = BankAccount(sam, balance=0, interest_pct=0)
        self.assertIs(sam.primary_bank_account, bank)
        model.run()
        self.assertLess(bank.balance + own.balance, 0.10)
        self.assertEqual([one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])


if __name__ == "__main__":
    unittest.main()
