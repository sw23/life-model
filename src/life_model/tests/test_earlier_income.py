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
from ..countries.us.tax.payments import EstimatedPayments, payments_of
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


def _model(start_month: int = 1, years: int = 3, start_year: int = 2026) -> LifeModel:
    config = FinancialConfig()
    # A scenario that sets a Medicare amount drops the published amounts of later years: 2026's are kept in all of them.
    config.apply_scenario("2026", {"healthcare": {"medicare": {"part_b_base_monthly_premium": 202.90}}})
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(
        start_year=start_year, start_month=start_month, end_year=start_year + years - 1, config=config, checks="strict"
    )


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
        model = _model(start_month=7)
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


class TestDeductionsOfAPartYear(unittest.TestCase):
    """The deductions for student loan interest (IRC §221(b)(2)) and for an IRA of someone with a plan at work
    (§219(g)) phase out with the year's AGI. A run that starts in July allows them on its return, which shows half the
    pay; the full year's AGI that programs read later allows what the full pay does. Single filer, 2026: interest phases
    out from 85,000 to 100,000, the IRA deduction from 81,000 to 91,000."""

    def _household(self, pay: float, *, start_month: int = 7, loan: bool = False, ira: bool = False, age: int = 40):
        model = _model(start_month=start_month)
        person = _person(model, age)
        Job401kAccount(job=_job(person, pay), after_tax_contrib_pct=1)
        account = TraditionalIRA(person, balance=0, growth_pct=0)
        if loan:
            StudentLoan(
                person,
                loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
                original_amount=160000,
                rate_pct=7.5,
                term_years=10,
                repayment_plan=StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN,
            )
        if ira:
            account.contribute(7500)
        return model, person

    def _agis(self, pay: float, **household) -> tuple[float, float]:
        """The first return's AGI and the full year's."""
        model, person = self._household(pay, **household)
        model.step_year()
        return us_profile(person).agi_history[2026], last_agi(person, 2027)

    def test_a_full_year_s_pay_past_the_phase_outs_allows_neither(self):
        for deductions, amount in (({"loan": True}, 2500), ({"ira": True}, 7500), ({"loan": True, "ira": True}, 10000)):
            with self.subTest(**deductions):
                filed, year = self._agis(140000, **deductions)
                self.assertAlmostEqual(filed, 70000 - amount, places=2)
                self.assertAlmostEqual(year, 140000, places=2)

    def test_within_a_phase_out_part_is_allowed(self):
        # 92,500 is half way through the range for interest, 86,000 through the one for the IRA: 7,500 x 1/2 = 3,750.
        self.assertAlmostEqual(self._agis(92500, loan=True)[1], 92500 - 1250, places=2)
        self.assertAlmostEqual(self._agis(86000, ira=True)[1], 86000 - 3750, places=2)
        # The interest phases out on the AGI after the IRA deduction: 88,000 less 7,500 x 3/10 is 85,750, and
        # 2,500 x (1 - 750/15,000) is allowed.
        self.assertAlmostEqual(self._agis(88000, loan=True, ira=True)[1], 85750 - 2375, places=2)

    def test_pay_under_the_phase_outs_keeps_what_was_paid(self):
        filed, year = self._agis(60000, loan=True, ira=True)
        self.assertLess(filed, 30000 - 7500 - 1000)
        self.assertAlmostEqual(year - 60000, filed - 30000, places=2)

    def test_only_the_amounts_are_figured_again(self):
        """The IRA contributions deducted on the return have no Form 8606 basis, and nothing is withdrawn."""
        model, person = self._household(140000, ira=True)
        model.step_year()
        (account,) = person.traditional_iras
        self.assertEqual((account.balance, account.nondeductible_basis), (7500, 0))
        self.assertAlmostEqual(us_profile(person).tax_returns[2026].agi, 62500, places=2)

    def test_a_loss_carried_forward_is_deducted_once(self):
        agis = []
        for loan in (False, True):
            model, person = self._household(140000, loan=loan)
            us_profile(person).capital_loss_carryforward = 20000
            model.step_year()
            agis.append(last_agi(person, 2027))
            self.assertAlmostEqual(us_profile(person).capital_loss_carryforward, 17000, places=2)
        self.assertAlmostEqual(agis[0], 137000, places=2)
        self.assertAlmostEqual(agis[1], 137000, places=2)

    def test_a_net_operating_loss_is_limited_by_the_full_year_s_income(self):
        # IRC §172(a)(2)(B): 80% of taxable income. A full year's 123,900 (140,000 less 16,100) takes all of 60,000.
        model, person = self._household(140000)
        us_profile(person).net_operating_loss_carryforward = 60000
        model.step_year()
        self.assertAlmostEqual(us_profile(person).agi_history[2026], 70000 - 0.8 * (70000 - 16100), places=2)
        self.assertAlmostEqual(last_agi(person, 2027), 80000, places=2)

    def test_the_second_year_s_student_loan_payment(self):
        model, person = self._household(140000, loan=True)
        model.step_year()
        model.step()
        (loan,) = person.student_loans
        self.assertAlmostEqual(loan.repayment._year_payment, 14000, places=2)  # 10%: 1,166.67 a month

    def test_medicare_s_second_and_third_years(self):
        # 110,000 is over the first threshold, 109,000.
        for deductions in ({"loan": True}, {"ira": True}):
            with self.subTest(**deductions):
                model, person = self._household(110000, age=67, **deductions)
                medicare = Medicare(person)
                charged = _medicare_months(model, medicare, 30)
                cfg = model.config.healthcare.medicare
                tier = cfg.irmaa_tiers[1]
                monthly = round(
                    tier.part_b_monthly + cfg.part_d_base_monthly_premium + tier.part_d_monthly_surcharge, 2
                )
                self.assertEqual(charged, [monthly] * 30)

    def test_the_safe_harbor_s_second_year(self):
        paid = []
        for start_month in (1, 7):
            model, person = self._household(140000, start_month=start_month, loan=True)
            us_profile(person).estimated_payments = EstimatedPayments(
                policy="safe_harbor", prior_year_tax=20000, prior_year_agi=140000
            )
            model.step_year()
            model.step_year()
            paid.append(payments_of(person, 2027).estimated_total)
        self.assertAlmostEqual(paid[0], paid[1], places=2)


class TestMarketplaceAdvance(unittest.TestCase):
    def _advance(self, *, start_month: int = 1, year: int = 2027) -> float:
        # From 2027, the last published year, so that the second year's table is the first's.
        model = _model(start_month=start_month, start_year=2027)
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
        self.assertAlmostEqual(self._advance(), self._advance(year=2028), places=2)

    def test_a_mid_year_start_does_not_raise_the_second_year_s(self):
        self.assertAlmostEqual(self._advance(start_month=7, year=2028), self._advance(year=2028), places=2)

    def test_a_deduction_the_full_year_s_pay_phases_out_does_not_earn_a_credit(self):
        # Two people: 400% of the poverty line is 84,600 (2025 guidelines, 21,150). 92,000 less a 7,500 IRA deduction is under it.
        model = _model(start_month=7)
        person = _person(model, 50)
        Child(person, "Kit", birth_year=2016)
        policy = Insurance(
            person,
            company="Plan",
            premium_annual=18000,
            coverage_amount=1000000,
            coverage=HealthCoverage(marketplace=MarketplaceCoverage(slcsp_monthly=1500, advance_monthly="estimate")),
        )
        Job401kAccount(job=_job(person, 92000), after_tax_contrib_pct=1)
        TraditionalIRA(person, balance=0, growth_pct=0).contribute(7500)
        while model.year < 2027:
            model.step()
        model.step()
        self.assertEqual(policy.coverage.ptc_months[-1][2], 0)


class TestEducationCreditReserve(unittest.TestCase):
    def _paid_by_plan(self, pay: float, *, ira: float = 0, year: int = 2026, **model) -> float:
        model = _model(**model)
        person = _person(model, 45)
        child = Child(person, "Kit", birth_year=2006)
        Plan529(person, balance=200000, growth_pct=0, beneficiary=child)
        Job401kAccount(job=_job(person, pay), after_tax_contrib_pct=1)
        if ira:
            TraditionalIRA(person, balance=0, growth_pct=0).contribute(ira)
        while model.year < year:
            model.step()
        model.step()
        return child.education_paid_by_529 / child.education_expenses_this_year

    def test_income_past_the_credit_s_range_keeps_nothing_back(self):
        self.assertAlmostEqual(self._paid_by_plan(300000), 1.0, places=6)

    def test_income_within_it_keeps_the_credit_s_expenses_back(self):
        self.assertLess(self._paid_by_plan(60000), 1.0)

    def test_a_deduction_the_full_year_s_pay_phases_out_does_not_count(self):
        # A single filer's credit ends at 90,000. 92,000 less a 7,500 IRA deduction, which 92,000 does not allow, is under it.
        self.assertAlmostEqual(self._paid_by_plan(92000, ira=7500, year=2027, start_month=7), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
