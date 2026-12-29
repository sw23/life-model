# Copyright 2023 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.roth_ira import RothIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .helpers import run_months

check_interest_table = {
    1: 5228.971130614779,
    2: 5463.732587816526,
    3: 5704.430800030053,
    4: 5951.215898629098,
    5: 6204.241811578181,
    6: 6463.6663594425345,
    7: 6729.651353825965,
    8: 7002.362698298062,
    9: 7281.970491873697,
    10: 7568.649135109362,
}


def get_bank_account():
    """Helper function to create a person for testing"""
    model = LifeModel()
    person = Person(family=Family(model), name="Test Person", age=30, retirement_age=65, spending=Spending(model))
    return BankAccount(person, company="Test Company")


class TestBank(unittest.TestCase):
    def test_bank_account(self):
        """Test bank account"""

        account = get_bank_account()

        self.assertEqual(account.balance, 0)
        self.assertEqual(account.interest_rate, 3.0)  # the economy's cash yield

        account.balance = 5000
        account.interest_rate = 2.5

        for i in range(1, 11):
            account.balance += 100
            # A year of monthly interest (interest accrues monthly; APR/12 compounds to the
            # same yearly figure up to floating-point rounding).
            run_months(account.model, account.step)
            self.assertAlmostEqual(account.balance, check_interest_table[i], places=8)


def _person(**economy):
    config = FinancialConfig()
    config.apply_scenario("test", {"economy": economy})
    model = LifeModel(start_year=2026, end_year=2030, seed=3, config=config)
    return Person(Family(model), "Test Person", 30, 65, Spending(model, base_annual=0))


class TestInterestConventions(unittest.TestCase):
    """The economy's cash yield is an effective yearly rate; a stated ``interest_pct`` is an APR unless it compounds
    annually."""

    def test_the_economys_yield_is_what_a_year_earns(self):
        person = _person(cash_yield=4.0)
        for compounding in (None, "monthly", "annual"):
            with self.subTest(compounding=compounding):
                account = BankAccount(person, balance=100_000, compounding=compounding)
                run_months(account.model, account.step)
                self.assertAlmostEqual(account.balance, 104_000.00, places=6)

    def test_a_stated_rate_is_nominal(self):
        person = _person(cash_yield=1.0)
        # (1 + 0.04 / 12) ** 12 = 1.0407415
        for compounding, expected in ((None, 104_074.15), ("monthly", 104_074.15), ("annual", 104_000.00)):
            with self.subTest(compounding=compounding):
                account = BankAccount(person, balance=100_000, interest_pct=4.0, compounding=compounding)
                run_months(account.model, account.step)
                self.assertAlmostEqual(account.balance, expected, places=2)

    def test_the_bank_earns_what_cash_in_an_investment_account_earns(self):
        # Every month, also when each month has its own yield.
        paths = {"cash_yield": {2026: 2.0, "2026-04": 0.9}}
        for economy in (
            {"mode": "path", "paths": paths},
            {"mode": "stochastic", "stochastic": {"cash_yield_mean": 4.0, "cash_yield_vol": 1.0}},
        ):
            with self.subTest(mode=economy["mode"]):
                person = _person(**economy)
                bank = BankAccount(person, balance=100_000)
                fund = RothIRA(person, balance=100_000, allocation={"cash": 100})
                for month in range(1, 13):
                    person.model.month = month
                    self.assertAlmostEqual(
                        bank.monthly_interest_rate, person.model.economy.monthly_rate("cash_yield", 2026, month)
                    )
                    bank.step()
                    fund.step()
                    self.assertAlmostEqual(bank.balance, fund.balance, places=6)

    def test_annual_yield(self):
        person = _person(cash_yield=4.0)
        self.assertEqual(BankAccount(person).annual_yield, 4.0)
        self.assertEqual(BankAccount(person, compounding="annual").annual_yield, 4.0)
        self.assertEqual(BankAccount(person, interest_pct=4.0, compounding="annual").annual_yield, 4.0)
        self.assertAlmostEqual(BankAccount(person, interest_pct=4.0).annual_yield, 4.0741543)
        account = BankAccount(person, interest_pct=4.0)
        account.interest_rate = None  # back to the economy's
        self.assertEqual((account.interest_rate, account.annual_yield), (4.0, 4.0))

    def test_banks_are_drawn_lowest_effective_yield_first(self):
        from ..people.payment_unit import PaymentUnit

        person = _person(cash_yield=4.0)
        nominal = BankAccount(person, company="A", balance=1, interest_pct=3.99)  # 4.063% a year
        economy = BankAccount(person, company="B", balance=1)  # 4%
        (unit,) = PaymentUnit.build(person.family)
        self.assertEqual(unit._bank_accounts_in_draw_order(), [economy, nominal])
