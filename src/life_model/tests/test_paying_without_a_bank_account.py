# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What somebody pays for beside the bills (a contribution plan, a savings sweep, a gift, a premium, a stock plan, the costs at
the end of life) comes out of the cash they hold when they have no bank account, as it would out of an account that pays no
interest."""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..account.fixed_income import FixedIncomeHolding
from ..charity.daf import DonorAdvisedFund
from ..charity.donation import Donation
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.roth_ira import RothIRA
from ..estate.trust import Trust, TrustType
from ..healthcare.medical_costs import MedicalCosts
from ..insurance.annuity import Annuity, AnnuityType
from ..insurance.life_insurance import LifeInsurance, LifeInsuranceType
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..work.job import Job, Salary
from ..work.stock import ESPP

COLUMNS = ("Net Worth", "Taxes", "Debt", "Brokerage Balance", "Tax-Free Balance", "Spending")


def household(banked: bool, *, years: int = 2, **config):
    model = LifeModel(start_year=2026, end_year=2025 + years, seed=1, checks="strict", **config)
    person = Person(Family(model), "Sam", age=40, retirement_age=65, spending=Spending(model, base_annual=30000))
    if banked:
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
    job = Job(person, company="Example Co", role="Clerk", salary=Salary(model, base_annual=100000))
    return model, person, job


class TestPayingWithoutABankAccount(unittest.TestCase):
    def same(self, add, *, years: int = 2, **config) -> list:
        """The household with what ``add(person, job)`` gives it, without a bank account and with an empty one: one result.
        Returns what ``add`` did, without the account first."""
        added, models, frames = [], [], []
        for banked in (False, True):
            model, person, job = household(banked, years=years, **config)
            added.append(add(person, job))
            frames.append(model.run().model_frame)
            models.append(model)
            self.assertEqual(model.invariant_violations, [])
        for column in (c for c in COLUMNS if c in frames[0].columns):
            for without, banked in zip(frames[0][column], frames[1][column], strict=True):
                self.assertAlmostEqual(without, banked, places=2, msg=column)
        return added

    def test_a_contribution_plan(self):
        def add(person, job):
            roth = RothIRA(person, balance=0, growth_pct=0)
            person.add_contribution_plan(ContributionPlan(account=roth, amount_annual=6000))
            return roth

        roth, _ = self.same(add)
        self.assertAlmostEqual(roth.balance, 12000, places=2)

    def test_a_savings_sweep(self):
        def add(person, job):
            fund = BrokerageAccount(person, company="Broker", balance=0, growth_pct=0, dividend_yield_pct=0)
            person.savings_policy = SavingsPolicy(cash_floor=5000, sweep_to=fund)
            return person, fund

        (person, fund), _ = self.same(add)
        self.assertAlmostEqual(person.cash, 5000, places=2)
        self.assertGreater(fund.balance, 50000)

    def test_a_gift_and_a_donor_advised_fund(self):
        def add(person, job):
            fund = DonorAdvisedFund(person, fund_name="Example Fund", balance=0)
            LifeEvents(person.model, [LifeEvent(2027, "give", lambda: fund.contribute(1500))])
            return Donation(person, "Example Charity", 2000), fund

        (gift, fund), _ = self.same(add)
        self.assertAlmostEqual(gift.stat_total_donated, 4000, places=2)
        self.assertAlmostEqual(fund.stat_total_contributions, 1500, places=2)

    def test_the_premium_of_a_life_policy(self):
        def add(person, job):
            return LifeInsurance(person, LifeInsuranceType.TERM, 500000, 50, term_years=20)

        policy, _ = self.same(add, years=3)
        self.assertTrue(policy.is_active)
        self.assertEqual((policy.total_premiums_paid, policy.consecutive_missed_payments), (3 * 600, 0))

    def test_a_policy_with_cash_for_its_premium_misses_none(self):
        model, person, _ = household(False, years=1)
        person.cash = 1000
        policy = LifeInsurance(person, LifeInsuranceType.TERM, 500000, 50, term_years=20)
        model.run()
        self.assertEqual((policy.total_premiums_paid, policy.consecutive_missed_payments), (600, 0))

    def test_a_certificate_of_deposit_pays_the_premium_too(self):
        """A policy misses no premium while the household has anything the bills can be paid from."""
        for reserve in (False, True):
            model, person, job = household(True, years=1)
            job.retire()
            FixedIncomeHolding(person, kind="cd", face=80000, rate_pct=3, maturity="2030-06", reserve=reserve)
            policy = LifeInsurance(person, LifeInsuranceType.TERM, 500000, 50, term_years=20)
            model.run()
            self.assertEqual((policy.total_premiums_paid, policy.consecutive_missed_payments), (600, 0))

    def test_a_stock_purchase_plan(self):
        def add(person, job):
            fund = BrokerageAccount(person, company="Broker", balance=0, growth_pct=0, dividend_yield_pct=0)
            ESPP(job, contribution_pct=5, disposition="hold", brokerage_account=fund)
            return fund

        fund, _ = self.same(add)
        self.assertGreater(fund.balance, 10000)

    def test_a_trust_and_an_annuity(self):
        def add(person, job):
            trust = Trust(person, TrustType.IRREVOCABLE, [], growth_rate=0)
            annuity = Annuity(person, annuity_type=AnnuityType.FIXED, balance=1000, rate_pct=0)
            events = [
                LifeEvent(2027, "fund the trust", lambda: trust.fund(3000)),
                LifeEvent(2027, "buy", lambda: annuity.deposit(2000)),
            ]
            LifeEvents(person.model, events)
            return trust, annuity

        (trust, annuity), _ = self.same(add)
        self.assertAlmostEqual(trust.balance, 3000, places=2)
        self.assertAlmostEqual(annuity.basis, 3000, places=2)

    def test_the_costs_at_the_end_of_life(self):
        def add(person, job):
            MedicalCosts(person)
            person.cash = person.cash if person.bank_accounts else 50000
            for bank in person.bank_accounts:
                bank.balance = 50000
            LifeEvents(person.model, [LifeEvent(2026, "die", person.die)])
            return person

        without, banked = (
            [e.message for e in person.model.event_log.list if "in end-of-life costs" in str(e.message)]
            for person in self.same(add, years=1)
        )
        self.assertEqual(without, banked)
        self.assertNotIn("$0 ", without[0])

    def test_with_two_currencies(self):
        """The cash is in the person's currency; what goes into an account in another is converted, with its cost."""
        config = FinancialConfig()
        fx = {"pairs": {"USD/CAD": {"rate": 1.25}}, "cost_pct": 1}
        config.apply_scenario("two currencies", {"economy": {"currencies": {"CAD": {}}, "fx": fx}})

        def add(person, job):
            fund = BrokerageAccount(person, company="Broker", balance=0, growth_pct=0, currency="CAD")
            person.add_contribution_plan(ContributionPlan(account=fund, amount_annual=6000))
            Donation(person, "Example Charity", 2000)
            return fund

        fund, _ = self.same(add, config=config)
        self.assertAlmostEqual(fund.balance, 12000, places=2)


if __name__ == "__main__":
    unittest.main()
