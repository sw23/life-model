# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year's tax projected from the year so far, for people with IRA basis: distributions and conversions are taxed by
the year's Form 8606, as December will. A quarter of 90% of the year's tax each is what the ``current_year`` estimates pay
(IRC §6654(d)(1)(A), (B)(i)). On the published 2026 year of the packaged ``tax_years`` table."""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..countries.us.profile import us_profile
from ..countries.us.tax.payments import EstimatedPayments, payments_of
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..policies import available_cash_after_tax
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


def _model() -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}})
    return LifeModel(start_year=2026, end_year=2026, config=config, checks="strict")


def _person(family, name, *, cash=100_000) -> Person:
    person = Person(family, name, 45, 90, Spending(family.model, 0), state="TX")
    BankAccount(person, company="Bank", balance=cash, interest_pct=0)
    return person


def _job(person, income, *, covered=False, business=False):
    job = Job(
        person,
        company=f"{person.name} Co",
        role="Clerk",
        salary=Salary(person.model, base_annual=income, raise_pct=0),
        **({"pay": BusinessProfit()} if business else {}),
    )
    if covered:
        Job401kAccount(job=job, pretax_contrib_pct=5, growth_pct=0)


class TestIRABasis(unittest.TestCase):
    """Alex has a business and a job with a workplace plan, and an IRA whose months are all alike."""

    def installments(
        self, *, profit=200_000, wages=24_000, balance=0, basis=0, put_in=0, converted=0, only=None, asks=False
    ):
        model = _model()
        self.alex = alex = _person(Family(model), "Alex", cash=900_000)
        _job(alex, wages, covered=True)
        _job(alex, profit, business=True)
        us_profile(alex).estimated_payments = EstimatedPayments(policy="current_year")
        ira = TraditionalIRA(alex, balance=balance, nondeductible_basis=basis, growth_pct=0)
        roth = RothIRA(alex, growth_pct=0)
        for month in range(1, 13):
            if only in (None, month):
                ira.contribute(put_in)
                convert_to_roth(alex, converted, source=ira, target=roth)
            model.step()
            if asks and month < 12:
                self.ask(alex)
        self.assertEqual(check_model(model), [])
        self.filed = us_profile(alex).tax_returns[2026]
        return [amount for _, amount in payments_of(alex, 2026).estimated][:3]

    def ask(self, person):
        def state():
            year = us_profile(person).ira_year
            accounts = [(ira.balance, ira.nondeductible_basis) for ira in person.traditional_iras]
            lots = [(lot.amount, lot.taxable) for roth in person.roth_iras for lot in roth.conversions.lots]
            entries = [(entry.source, entry.amount) for entry in person.income.entries]
            return accounts, lots, entries, year.recovered, year.nondeductible, [d.untaxed for d in year.distributions]

        before = state()
        for filing in PaymentUnit.for_member(person).coordinator.filing_units("US"):
            filing.state.projected_taxes()
        available_cash_after_tax(person)
        self.assertEqual(state(), before)

    def assert_quarters(self, paid):
        self.assertEqual(len(paid), 3)
        for installment in paid:
            self.assertAlmostEqual(installment, 0.9 * self.filed.tax_for_estimates / 4, places=2)

    def test_a_backdoor_roth(self):
        # Nothing of what goes in is deductible, and nothing of what is converted is taxed.
        without = self.installments()
        income = self.filed.agi
        for terms in ({"put_in": 625, "converted": 625}, {"put_in": 7_500, "converted": 7_500, "only": 2}):
            with self.subTest(**terms):
                paid = self.installments(**terms)
                self.assertAlmostEqual(self.filed.agi, income)
                self.assert_quarters(paid)
                self.assertAlmostEqual(paid[0], without[0], places=2)

    def test_basis_from_before(self):
        # 12,000 converted. Without contributions 12,000 x 40,000 / 100,000 is untaxed, with 6,000 of them 12,000 x 46,000 /
        # 106,000.
        without = self.installments() and self.filed.agi
        for put_in, untaxed in ((0, 4_800), (500, 12_000 * 46 / 106)):
            with self.subTest(put_in=put_in):
                paid = self.installments(balance=100_000, basis=40_000, put_in=put_in, converted=1_000)
                self.assertAlmostEqual(self.filed.agi, without + 12_000 - untaxed, places=2)
                self.assert_quarters(paid)

    def test_contributions_deductible_in_part(self):
        paid = self.installments(profit=20_000, wages=70_000, balance=100_000, basis=40_000, put_in=500, converted=100)
        self.assertTrue(0 < self.filed.adjustments["ira_deduction"] < 6_000)
        self.assert_quarters(paid)

    def test_asking_changes_nothing(self):
        terms = {"balance": 100_000, "basis": 40_000, "put_in": 500, "converted": 1_000}
        paid, filed = self.installments(**terms), self.filed
        self.assertEqual(self.installments(asks=True, **terms), paid)
        self.assertEqual((self.filed.agi, self.filed.total_tax), (filed.agi, filed.total_tax))


if __name__ == "__main__":
    unittest.main()
