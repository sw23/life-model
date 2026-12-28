# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Programs that read an earlier year's income, in a run's first years: Medicare, the marketplace's advance credit, the
Repayment Assistance Plan and a 529 plan's education credit reserve.

Before the first return is filed they use a full year's income at the current rate. A run that starts mid-year files a
first return for part of a year; they read a full year's income for it."""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.medicare import Medicare
from ..countries.us.agents.plan529 import Plan529
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.earlier_income import last_agi
from ..countries.us.profile import us_profile
from ..countries.us.tax.ptc import MarketplaceCoverage
from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..dependents.child import Child
from ..insurance.coverage import HealthCoverage
from ..insurance.general_insurance import Insurance
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary


def _model(start_month: int = 1, years: int = 3, checks: str = "strict") -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=2026, start_month=start_month, end_year=2025 + years, config=config, checks=checks)


def _person(model: LifeModel, age: int, balance: float = 500000, spending: float = 0) -> Person:
    person = Person(Family(model), "Alex", age=age, retirement_age=90, spending=Spending(model, spending))
    BankAccount(person, company="Bank", balance=balance, interest_pct=0)
    return person


def _job(person: Person, pay: float, **salary) -> Job:
    return Job(person, company="Co", role="R", salary=Salary(person.model, base_annual=pay, raise_pct=0, **salary))


def _medicare_months(model: LifeModel, medicare: Medicare, months: int) -> list[float]:
    """The premium charged in each of the next ``months`` months."""
    charged = []
    before = medicare.stat_medical_costs
    for _ in range(months):
        january = model.month == 1
        model.step()
        total = medicare.stat_medical_costs
        charged.append(round(total if january else total - before, 2))
        before = total
    return charged


class TestMedicareFirstYears(unittest.TestCase):
    def _tier_monthly(self, model: LifeModel, index: int) -> float:
        cfg = model.config.healthcare.medicare
        tier = cfg.irmaa_tiers[index]
        return round(tier.part_b_monthly + cfg.part_d_base_monthly_premium + tier.part_d_monthly_surcharge, 2)

    def test_high_pay_is_surcharged_from_the_first_month(self):
        model = _model()
        person = _person(model, 67)
        medicare = Medicare(person)
        _job(person, 180000)
        self.assertEqual(_medicare_months(model, medicare, 24), [self._tier_monthly(model, 3)] * 24)

    def test_the_first_year_s_income_is_figured_once(self):
        model = _model()
        person = _person(model, 67)
        medicare = Medicare(person)
        _job(person, 90000)
        base = self._tier_monthly(model, 0)
        first = _medicare_months(model, medicare, 3)
        person.income.add(IncomeType.ORDINARY, 100000, source="roth_conversion")
        self.assertEqual(first + _medicare_months(model, medicare, 9), [base] * 12)

    def test_an_income_built_after_medicare_counts(self):
        premiums = []
        for medicare_first in (True, False):
            model = _model(years=1)
            person = _person(model, 67)
            medicare = Medicare(person) if medicare_first else None
            _job(person, 180000)
            medicare = medicare or Medicare(person)
            premiums.append(_medicare_months(model, medicare, 1))
        self.assertEqual(premiums[0], premiums[1])

    def test_a_mid_year_start_keeps_a_full_year_s_tier(self):
        model = _model(start_month=7)
        person = _person(model, 67)
        medicare = Medicare(person)
        _job(person, 180000)
        self.assertEqual(_medicare_months(model, medicare, 30), [self._tier_monthly(model, 3)] * 30)

    def test_asking_before_the_run_starts_does_not_fix_the_answer(self):
        model = _model()
        person = _person(model, 67)
        medicare = Medicare(person)
        _job(person, 180000)
        self.assertEqual(medicare.lookback_magi(), 0.0)
        self.assertEqual(_medicare_months(model, medicare, 1), [self._tier_monthly(model, 3)])


class TestPartYearReturn(unittest.TestCase):
    def test_the_return_keeps_its_own_agi(self):
        model = _model(start_month=7)
        person = _person(model, 40)
        _job(person, 60000)
        model.step_year()
        self.assertAlmostEqual(us_profile(person).agi_history[2026], 30000, places=2)
        self.assertAlmostEqual(last_agi(person, 2027), 60000, places=2)

    def test_a_full_year_s_return_is_read_as_filed(self):
        model = _model()
        person = _person(model, 40)
        _job(person, 60000, bonus_pct=10)
        model.step_year()
        self.assertEqual(us_profile(person).full_year_agi, {})
        self.assertAlmostEqual(last_agi(person, 2027), 66000, places=2)

    def test_a_bonus_counts_once(self):
        model = _model(start_month=7)
        person = _person(model, 40)
        _job(person, 60000, bonus_pct=10, bonus_month=9)
        model.step_year()
        self.assertAlmostEqual(last_agi(person, 2027), 66000, places=2)

    def test_required_withdrawals_count_for_the_whole_year(self):
        # The checker expects a whole year's minimum of a part year's withdrawals.
        model = _model(start_month=7, checks="off")
        person = _person(model, 77)
        TraditionalIRA(person, balance=800000, growth_pct=0)
        model.step_year()
        filed = us_profile(person).agi_history[2026]
        self.assertGreater(filed, 0)
        self.assertAlmostEqual(last_agi(person, 2027), 2 * filed, places=2)

    def test_withdrawals_for_the_bills_count_for_the_whole_year(self):
        model = _model(start_month=7)
        person = _person(model, 64, balance=0, spending=60000)
        TraditionalIRA(person, balance=2000000, growth_pct=0)
        model.step_year()
        filed = us_profile(person).agi_history[2026]
        self.assertGreater(filed, 30000)
        self.assertAlmostEqual(last_agi(person, 2027), 2 * filed, places=2)

    def test_the_second_year_s_student_loan_payment(self):
        model = _model(start_month=7)
        person = _person(model, 28)
        _job(person, 60000)
        loan = StudentLoan(
            person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=50000,
            rate_pct=6,
            term_years=10,
            repayment_plan=StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN,
        )
        model.step()
        first = loan.repayment._year_payment
        model.step_year()
        model.step()
        # The same pay, so nearly the same payment: the return also deducts the loan's interest.
        self.assertAlmostEqual(first, 3000, places=2)
        self.assertAlmostEqual(loan.repayment._year_payment, 3000, delta=100)


class TestMarketplaceAdvance(unittest.TestCase):
    def _advance(self, *, start_month: int = 1, year: int = 2026) -> float:
        model = _model(start_month=start_month)
        person = _person(model, 50)
        policy = Insurance(
            person,
            company="Plan",
            premium_annual=9000,
            coverage_amount=1000000,
            coverage=HealthCoverage(marketplace=MarketplaceCoverage(slcsp_monthly=750, advance_monthly="estimate")),
        )
        _job(person, 40000)
        while model.year < year:
            model.step()
        model.step()
        return policy.coverage.ptc_months[-1][2]

    def test_the_first_year_has_an_estimate(self):
        self.assertGreater(self._advance(), 0)
        self.assertAlmostEqual(self._advance(), self._advance(year=2027), places=2)

    def test_a_mid_year_start_does_not_raise_the_second_year_s(self):
        self.assertAlmostEqual(self._advance(start_month=7, year=2027), self._advance(year=2027), places=2)


class TestEducationCreditReserve(unittest.TestCase):
    def _paid_by_plan(self, pay: float, **model) -> float:
        model = _model(**model)
        person = _person(model, 45)
        child = Child(person, "Kit", birth_year=2006)
        Plan529(person, balance=200000, growth_pct=0, beneficiary=child)
        Job401kAccount(job=_job(person, pay), pretax_contrib_pct=0)
        model.step()
        return child.education_paid_by_529 / child.education_expenses_this_year

    def test_income_past_the_credit_s_range_keeps_nothing_back(self):
        self.assertAlmostEqual(self._paid_by_plan(300000), 1.0, places=6)

    def test_income_within_it_keeps_the_credit_s_expenses_back(self):
        self.assertLess(self._paid_by_plan(60000), 1.0)


if __name__ == "__main__":
    unittest.main()
