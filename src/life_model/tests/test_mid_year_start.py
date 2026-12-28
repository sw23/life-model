# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A run that starts mid-year simulates part of its first year: the year's required minimum withdrawal and estimated tax
are for that part, and the second year's safe harbor is on a full year's tax."""

import datetime
import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.accounts import required_min_distrib
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.invariants import rmd_minimum
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.policies import RothConversionPolicy
from ..countries.us.profile import us_profile
from ..countries.us.tax.payments import EstimatedPayments, payments_of, underpayment_penalty
from ..invariants import InvariantError
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


def _model(start_month: int = 1, years: int = 3) -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=2026, start_month=start_month, end_year=2025 + years, config=config, checks="strict")


def _person(model: LifeModel, age: int, balance: float = 500000, spending: float = 0) -> Person:
    person = Person(Family(model), "Alex", age=age, retirement_age=90, spending=Spending(model, spending))
    BankAccount(person, company="Bank", balance=balance, interest_pct=0)
    return person


def _business(person: Person, profit: float) -> Job:
    salary = Salary(person.model, base_annual=profit, raise_pct=0)
    return Job(person, company="Self", role="R", salary=salary, pay=BusinessProfit())


class TestRequiredWithdrawals(unittest.TestCase):
    BALANCE = 800_000

    def _year(self, model: LifeModel) -> float:
        return required_min_distrib(77, self.BALANCE, config=model.config)

    def _plan(self, person: Person) -> Job401kAccount:
        salary = Salary(person.model, base_annual=0, raise_pct=0)
        job = Job(person, company="Co", role="R", salary=salary)
        return Job401kAccount(job, pretax_balance=self.BALANCE, growth_pct=0)

    def test_half_a_year_takes_half_the_minimum(self):
        for make in (lambda p: TraditionalIRA(p, balance=self.BALANCE, growth_pct=0), self._plan):
            with self.subTest(make=make):
                model = _model(start_month=7)
                account = make(_person(model, 77))
                model.step_year()  # strict
                self.assertAlmostEqual(account.stat_required_min_distrib, self._year(model) / 2, places=2)

    def test_after_a_month_the_other_months_remain(self):
        model = _model(start_month=7)
        ira = TraditionalIRA(_person(model, 77), balance=self.BALANCE, growth_pct=0)
        model.step()
        self.assertAlmostEqual(ira.minimum.remaining(), self._year(model) * 5 / 12, places=2)

    def test_a_conversion_pays_only_the_part_year_s_minimum_first(self):
        model = _model(start_month=7)
        person = _person(model, 77)
        ira = TraditionalIRA(person, balance=self.BALANCE, growth_pct=0)
        RothIRA(person, balance=0, growth_pct=0)
        person.roth_conversion_policy = RothConversionPolicy(amount_annual=50_000)
        model.step_year()
        self.assertAlmostEqual(ira.stat_required_min_distrib, self._year(model) / 2, places=2)

    def test_a_shortfall_is_still_reported(self):
        model = _model(start_month=7)
        TraditionalIRA(_person(model, 77), balance=self.BALANCE, growth_pct=0)
        unpaid = mock.patch.object(TraditionalIRA, "pre_step", lambda self: None)
        with unpaid, self.assertRaises(InvariantError) as raised:
            model.step_year()
        self.assertIn(rmd_minimum.__name__, str(raised.exception))
        self.assertIn(f"required {self._year(model) / 2:,.2f}", str(raised.exception))


class TestEstimatedTax(unittest.TestCase):
    PROFIT = 100_000

    def _run(self, start_month: int, policy: str = "safe_harbor", years: int = 2, **kwargs):
        """Each year's return and instalments of a business owner whose earlier tax was a full year's."""
        model = _model(start_month=start_month, years=years)
        person = _person(model, 45)
        full = kwargs.pop("prior_year_tax", None) or self._full_year_tax()
        us_profile(person).estimated_payments = EstimatedPayments(
            policy=policy, prior_year_tax=full, prior_year_agi=kwargs.pop("prior_year_agi", 90_000)
        )
        _business(person, kwargs.pop("profit", self.PROFIT))
        for _ in range(years):
            model.step_year()
        profile = us_profile(person)
        return [(profile.tax_returns[y], payments_of(person, y)) for y in range(2026, 2026 + years)]

    def _full_year_tax(self, profit: float = PROFIT) -> float:
        model = _model()
        person = _person(model, 45)
        _business(person, profit)
        model.step_year()
        return us_profile(person).tax_returns[2026].tax_for_estimates

    def test_the_second_year_pays_a_full_year_s_tax(self):
        full = self._full_year_tax()
        for start_month in (3, 7, 10):
            with self.subTest(start_month=start_month):
                second, record = self._run(start_month)[1]
                self.assertAlmostEqual(second.estimated_tax_payments, full, delta=1)
                self.assertEqual([round(a / full, 3) for _, a in record.estimated], [0.25] * 3)
                self.assertEqual(second.estimated_tax_penalty, 0)

    def test_the_first_return_stays_as_filed(self):
        first, _ = self._run(7)[0]
        self.assertLess(first.tax_for_estimates, self._full_year_tax() / 2)

    def test_a_high_income_is_judged_on_the_full_year(self):
        # 180,000 of profit is over the 150,000 threshold; half of it is not: 110% of last year's tax.
        full = self._full_year_tax(180_000)
        second, _ = self._run(7, profit=180_000, prior_year_tax=full, prior_year_agi=170_000)[1]
        self.assertAlmostEqual(second.estimated_tax_payments, 1.1 * full, delta=2)

    def test_the_first_year_pays_for_the_months_simulated(self):
        full = self._full_year_tax()
        first, record = self._run(7)[0]
        self.assertAlmostEqual(first.estimated_tax_payments, full / 2, delta=1)
        self.assertEqual([(i, round(a / full, 3)) for i, a in record.estimated], [(2, 0.25), (3, 0.25)])

    def test_no_penalty_for_instalments_due_before_the_start(self):
        for start_month in (3, 7, 10):
            for policy in ("safe_harbor", "current_year"):
                with self.subTest(start_month=start_month, policy=policy):
                    first, _ = self._run(start_month, policy)[0]
                    self.assertEqual(first.estimated_tax_penalty, 0)

    def test_withholding_is_expected_for_the_months_simulated(self):
        # Pay and a business: September's instalment is about half of what the withholding leaves (the projection
        # leaves out the year-end deduction for half the self-employment tax, as it does in a full year).
        model = _model(start_month=7, years=1)
        person = _person(model, 45)
        us_profile(person).estimated_payments = EstimatedPayments(policy="current_year", prior_year_tax=30_000)
        salary = Salary(model, base_annual=90_000, raise_pct=0)
        Job(person, company="Co", role="R", salary=salary, payroll=PayrollDeductions(withholding="w4_default"))
        _business(person, 60_000)
        model.step_year()
        filed = us_profile(person).tax_returns[2026]
        september = payments_of(person, 2026).estimated[0][1]
        self.assertGreater(september, 0)
        self.assertAlmostEqual(september, filed.estimated_tax_payments / 2, delta=0.1 * september)

    def test_the_penalty_skips_the_instalments_before_the_first_one_due(self):
        def form_2210(withholding: float):
            return underpayment_penalty(
                2025,
                10_000,
                withholding,
                [],
                prior_year_tax=12_000,
                prior_year_agi=90_000,
                separate=False,
                config=FinancialConfig(),
                first_installment=2,
            )

        form = form_2210(0.0)
        self.assertEqual(form.required_annual_payment, 9_000)
        self.assertEqual(form.underpayments, (0.0, 0.0, 4_500.0, 4_500.0))
        dates = (datetime.date(2025, 9, 15), datetime.date(2026, 1, 15))
        rate = {d: (datetime.date(2026, 4, 15) - d).days for d in dates}
        self.assertAlmostEqual(form.penalty, sum(4_500 * 0.07 * n / 365 for n in rate.values()), delta=0.01)
        self.assertEqual(form_2210(9_000.0).penalty, 0)


if __name__ == "__main__":
    unittest.main()
