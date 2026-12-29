# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Income-driven repayment: the Repayment Assistance Plan (RAP)."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus
from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit

RAP = StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN


def _borrower(prior_agi: float | None = 40000):
    model = LifeModel(start_year=2027, end_year=2027)
    person = Person(Family(model), "Grad", age=28, retirement_age=67, spending=Spending(model, 0))
    BankAccount(person, company="Bank", balance=100000, interest_pct=0)
    if prior_agi is not None:
        person.agi_history[2026] = prior_agi
    return model, person


def _loan(person, amount=50000.0, rate=6.0, loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED):
    return StudentLoan(
        person,
        loan_type=loan_type,
        original_amount=amount,
        rate_pct=rate,
        term_years=10,
        school_name="State U",
        repayment_plan=RAP,
    )


class TestRapPaymentFormula(unittest.TestCase):
    def test_income_tiers(self):
        _model, person = _borrower()
        loan = _loan(person)
        cases = [(9000, 120), (15000, 150), (55000, 2750), (100000, 9000), (150000, 15000)]
        for agi, expected in cases:
            with self.subTest(agi=agi):
                self.assertAlmostEqual(loan.rap_annual_payment(agi), expected, places=2)

    def test_dependent_credit_and_monthly_floor(self):
        _model, person = _borrower()
        person.add_child("A", birth_year=2020)
        person.add_child("B", birth_year=2022)
        loan = _loan(person)
        # 5% x 55,000 = 2,750 less $50/month x 2 dependents = 1,550.
        self.assertAlmostEqual(loan.rap_annual_payment(55000), 1550, places=2)
        # Credits can't push below $10/month.
        self.assertAlmostEqual(loan.rap_annual_payment(15000), 120, places=2)

    def test_private_loans_are_ineligible(self):
        _model, person = _borrower()
        with self.assertRaises(ValueError):
            _loan(person, loan_type=StudentLoanType.PRIVATE)


class TestRapPercentAtAThreshold(unittest.TestCase):
    """20 U.S.C. 1087e(q)(4)(B)(iv): "more than $20,000 and not more than $30,000, is 2 percent"."""

    def setUp(self):
        self.loan = _loan(_borrower()[1])

    def test_cents_above_a_threshold_are_more_than_it(self):
        self.assertAlmostEqual(self.loan.rap_annual_payment(20_000), 200.00, places=2)
        self.assertAlmostEqual(self.loan.rap_annual_payment(20_000.50), 400.01, places=2)
        self.assertAlmostEqual(self.loan.rap_annual_payment(100_000.50), 10_000.05, places=2)

    def test_floating_point_noise_is_not_above_it(self):
        self.assertAlmostEqual(self.loan.rap_annual_payment(20_000.000000001), 200.00, places=2)


class TestRapServicing(unittest.TestCase):
    def test_interest_waived_and_principal_matched(self):
        """$50k at 6% with $40k AGI: $100/month against $250 of interest.

        Each month $100 goes to interest, the other $150 of interest is waived, and the $50 match
        cuts principal by $50: after a year the balance is $49,400 and the borrower paid $1,200.
        """
        _model, person = _borrower(prior_agi=40000)
        loan = _loan(person)
        paid = loan.service_year()
        self.assertAlmostEqual(paid, 1200.0, places=2)
        self.assertAlmostEqual(loan.principal, 50000 - 12 * 50, delta=0.01)
        self.assertAlmostEqual(loan.interest_paid_this_year, 1200.0, places=2)

    def test_balance_forgiven_after_thirty_years_as_taxable_income(self):
        _model, person = _borrower(prior_agi=40000)
        loan = _loan(person)
        loan.qualifying_payments = 12 * 30 - 12  # this year's 12 payments complete the horizon
        loan.service_year()
        self.assertEqual(loan.principal, 0.0)
        self.assertAlmostEqual(loan.forgiven_amount, 50000 - 12 * 50, delta=0.01)
        self.assertAlmostEqual(person.income.ordinary_taxable, loan.forgiven_amount, places=2)

    def test_in_simulation_the_payment_follows_last_years_agi(self):
        model, person = _borrower(prior_agi=40000)
        loan = _loan(person)
        model.step_year()
        self.assertAlmostEqual(loan.principal, 49400.0, delta=0.01)
        self.assertEqual(person.debt, 0)


class TestRapWithoutAnEarlierReturn(unittest.TestCase):
    """The first year of a run has no return to read: the plan uses the year's income, projected to a full year."""

    def _first_year(self, start_month=None, **salary):
        model = LifeModel(start_year=2027, start_month=start_month, end_year=2028)
        person = Person(Family(model), "Grad", age=28, retirement_age=67, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=100000, interest_pct=0)
        Job(person, company="Co", role="Analyst", salary=Salary(model, base_annual=60000, **salary))
        return model, person, _loan(person)

    def _year_payment(self, model, loan):
        model.step()
        return loan.repayment._year_payment

    def test_a_months_pay_is_not_the_years_income(self):
        model, _person, loan = self._first_year()
        # 5% of a year's $60,000, not the $120 minimum that January's $5,000 would give.
        self.assertAlmostEqual(self._year_payment(model, loan), 3000, places=2)
        model.run()
        self.assertAlmostEqual(loan.interest_paid_this_year + loan.principal_paid_this_year, 3000, delta=700)

    def test_a_run_that_starts_mid_year(self):
        model, _person, loan = self._first_year(start_month=7)
        self.assertAlmostEqual(self._year_payment(model, loan), 3000, places=2)

    def test_a_bonus_counts_once(self):
        model, _person, loan = self._first_year(bonus_pct=10, bonus_month=1)
        # January pays $5,000 and the $6,000 bonus: 6% of $66,000, not of twelve bonuses.
        self.assertAlmostEqual(self._year_payment(model, loan), 3960, places=2)

    def test_a_bonus_paid_before_the_first_payment_counts_once(self):
        model, _person, loan = self._first_year(bonus_pct=10, bonus_month=1)
        loan.in_deferment = True
        for _ in range(5):
            model.step()
        loan.in_deferment = False
        self.assertAlmostEqual(self._year_payment(model, loan), 3960, places=2)

    def test_business_profit_counts_its_extra_receipts_once(self):
        model = LifeModel(start_year=2027, end_year=2027)
        person = Person(Family(model), "Owner", age=40, retirement_age=67, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=100000, interest_pct=0)
        salary = Salary(model, base_annual=60000, bonus_pct=10, bonus_month=1)
        Job(person, company="Shop", role="Owner", salary=salary, pay=BusinessProfit())
        self.assertAlmostEqual(self._year_payment(model, _loan(person)), 3960, places=2)

    def test_other_one_time_income_counts_once(self):
        model, person, loan = self._first_year()
        person.income.add_wages(9000, 9000, source="rsu_vest")
        # 6% of $60,000 of pay and the $9,000 vest.
        self.assertAlmostEqual(self._year_payment(model, loan), 4140, places=2)

    def test_separate_returns_count_only_the_borrower_s(self):
        model, person, loan = self._first_year()
        spouse = Person(person.family, "Spouse", age=28, retirement_age=67, spending=Spending(model, 0))
        BankAccount(spouse, company="Bank", balance=100000, interest_pct=0)
        Job(spouse, company="Co", role="Analyst", salary=Salary(model, base_annual=45000))
        person.get_married(spouse)
        for member in (person, spouse):
            member.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        self.assertAlmostEqual(self._year_payment(model, loan), 3000, places=2)

    def test_a_joint_return_counts_both_incomes(self):
        model, person, loan = self._first_year()
        spouse = Person(person.family, "Spouse", age=28, retirement_age=67, spending=Spending(model, 0))
        BankAccount(spouse, company="Bank", balance=100000, interest_pct=0)
        Job(spouse, company="Co", role="Analyst", salary=Salary(model, base_annual=45000))
        person.get_married(spouse)
        # What next year's payment reads from the joint return: 10% of $105,000.
        self.assertAlmostEqual(self._year_payment(model, loan), 10500, places=2)

    def test_the_projection_leaves_the_years_income_alone(self):
        model, person, loan = self._first_year()
        self._year_payment(model, loan)
        before = [(e.source, e.amount) for e in person.income.entries]
        loan.rap_annual_payment()
        self.assertEqual([(e.source, e.amount) for e in person.income.entries], before)
        model.run()
        self.assertAlmostEqual(model.tax_returns[2027].wages, 60000, places=2)

    def test_a_filed_return_is_still_what_counts(self):
        model, _person, loan = self._first_year()
        model.step_year()
        agi = model.tax_returns[2027].agi
        self.assertAlmostEqual(self._year_payment(model, loan), loan.rap_annual_payment(agi), places=6)


if __name__ == "__main__":
    unittest.main()
