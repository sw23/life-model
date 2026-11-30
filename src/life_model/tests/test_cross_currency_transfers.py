# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Money that crosses a currency at an inheritance, a one-time expense, a payroll clawback and a forced sale.

Rates (fixed, no spread): 4 ZZD and 8 ZYD per USD, 2 ZYD per ZZD.

* **Inheritance.** Dee lives in ZZ (ZZD); her heir Kai lives in ZY (ZYD). Dee's 400 ZZD of unpaid-bills debt becomes
  **800 ZYD** of Kai's. A 1,000 USD traditional IRA inherited as a lump sum lands in Kai's ZYD bank as **8,000 ZYD**,
  with 1,000 USD of income; under the ten-year rule it becomes an inherited account that keeps its **1,000 USD**.
* **A one-time expense** of 100 ZZD on a ZY resident's ZYD spending is **200 ZYD**.
* **A payroll clawback** of 500 ZZD from a ZZ job paid into an empty ZYD bank is carried as **1,000 ZYD** of debt.
* **A forced sale**: a ZZ resident whose bank is empty sells 400 ZZD of brokerage a month for her bills, 4,800 ZZD a
  year: the year's forced-sale tally, kept in the reporting currency (USD), is 4,800 / 4 = **1,200**.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..account.inherited import InheritedPretaxAccount
from ..account.traditional_IRA import TraditionalIRA
from ..ledger import debt_label
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config


def _model() -> LifeModel:
    return LifeModel(start_year=2030, end_year=2030, seed=1, config=stub_fx_config())


class TestCrossCurrencyTransfers(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = _model()
        family = Family(self.model)
        self.dee = Person(family, "Dee", 80, 65, Spending(self.model, base_annual=0), country="ZZ")
        self.kai = Person(family, "Kai", 50, 65, Spending(self.model, base_annual=0), country="ZY")
        self.bank = BankAccount(self.kai, company="ZY Bank", balance=0.0, interest_pct=0.0)
        self.assertTrue(self.model.multi_currency)

    def test_the_decedents_debt_is_the_heirs_in_the_heirs_currency(self):
        self.dee.add_debt(400.0, cause="unpaid bills")
        self.dee._pass_cash_and_debt_to(self.kai)
        self.assertEqual(self.dee.debt, 0)
        self.assertAlmostEqual(self.kai.debt, 800.0, places=6)
        frame = self.model.ledger.to_frame()
        moved = frame[(frame.from_account == debt_label(self.kai)) & (frame.kind == "inheritance")]
        self.assertAlmostEqual(moved.amount.sum(), 800.0, places=6)
        self.assertEqual(set(moved.currency), {"ZYD"})

    def test_a_lump_sum_lands_converted(self):
        self.model.config.apply_scenario("lump", {"estate": {"inherited_pretax_mode": "lump_sum"}})
        ira = TraditionalIRA(self.dee, balance=1_000.0, jurisdiction="US")
        ira.balance = 0.0
        self.dee._distribute_inherited_pretax(1_000.0, self.kai, [(ira, 1_000.0)])
        self.assertAlmostEqual(self.bank.balance, 8_000.0, places=6)
        (entry,) = [e for e in self.kai.income.entries if e.source == "inherited"]
        self.assertEqual(
            (entry.income_type, entry.amount, entry.currency), (IncomeType.PRETAX_DISTRIBUTION, 1_000.0, "USD")
        )

    def test_a_ten_year_account_keeps_the_source_currency(self):
        ira = TraditionalIRA(self.dee, balance=1_000.0, jurisdiction="US")
        ira.balance = 0.0
        self.dee._distribute_inherited_pretax(1_000.0, self.kai, [(ira, 1_000.0)])
        (account,) = [a for a in self.model.agents if isinstance(a, InheritedPretaxAccount)]
        self.assertEqual((account.balance, account.currency, account.person), (1_000.0, "USD", self.kai))
        self.assertEqual(self.bank.balance, 0.0)

    def test_a_one_time_expense_in_another_currency_is_converted(self):
        self.kai.spending.add_expense(100.0, category="insurance_premium", currency="ZZD")
        self.assertAlmostEqual(self.kai.spending.unpaid_one_time_expenses, 200.0, places=6)
        self.kai.spending.add_expense(50.0, currency="ZYD")
        self.assertAlmostEqual(self.kai.spending.unpaid_one_time_expenses, 250.0, places=6)

    def test_a_clawback_shortfall_is_debt_in_the_owners_currency(self):
        job = Job(self.kai, company="ZZ Co", salary=Salary(self.model, base_annual=0.0), jurisdiction="ZZ")
        clearing = job._pay_account(self.bank)
        self.assertEqual(clearing, f"Payroll:{job.unique_id}")
        job._remit(-500.0, clearing, "clawback")
        self.assertAlmostEqual(self.kai.debt, 1_000.0, places=6)


class TestForcedSaleTally(unittest.TestCase):
    def test_the_tally_is_in_the_reporting_currency(self):
        register_stub_countries(self)
        model = _model()
        person = Person(Family(model), "Fay", 50, 65, Spending(model, base_annual=4_800), country="ZZ")
        BankAccount(person, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        BrokerageAccount(person, company="Broker", balance=10_000, growth_pct=0.0, dividend_yield_pct=0.0)
        self.assertEqual(model.reporting_currency, "USD")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(12):
                model.step()
        self.assertAlmostEqual(person.stat_forced_sales, 1_200.0, places=6)
