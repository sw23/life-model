# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Income-driven repayment: the Repayment Assistance Plan (RAP)."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus
from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..dependents.dependent import Dependent
from ..lifeevents import LifeEvent, LifeEvents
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


def _loan(person, amount=50000.0, rate=6.0, loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED, extra=0.0):
    return StudentLoan(
        person,
        loan_type=loan_type,
        original_amount=amount,
        rate_pct=rate,
        term_years=10,
        school_name="State U",
        repayment_plan=RAP,
        extra_principal_monthly=extra,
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


class TestRapOnePaymentForAllLoans(unittest.TestCase):
    """20 U.S.C. 1087e(q)(1)(A): the payment is the borrower's, "for all of the loans of the borrower" on the plan."""

    def test_two_loans_pay_what_one_does(self):
        # 5% of 60,000 is 3,000 a year.
        balances = []
        for amounts in ([40_000], [20_000, 20_000], [30_000, 5_000, 5_000]):
            _model, person = _borrower(60_000)
            loans = [_loan(person, amount) for amount in amounts]
            for _ in range(12):
                self.assertAlmostEqual(sum(loan.service_month() for loan in loans), 250.00, places=6)
            balances.append(sum(loan.principal for loan in loans))
        # The first month's interest is 200, so 50 goes to principal and nothing is matched.
        self.assertAlmostEqual(balances[0], balances[1], places=6)
        self.assertAlmostEqual(balances[0], balances[2], places=6)

    def test_in_simulation(self):
        model, person = _borrower(60_000)
        loans = [_loan(person, 20_000), _loan(person, 20_000)]
        model.step_year()
        paid = sum(loan.interest_paid_this_year + sum(loan.stat_principal_payment_history) for loan in loans)
        self.assertAlmostEqual(paid, 3_000, places=6)

    def test_interest_on_every_loan_comes_before_principal(self):
        """(q)(1)(B). At 6% of 70,000, 350 a month: 100 + 50 of interest, then 200 of principal, by balance."""
        _model, person = _borrower(70_000)
        high, low = _loan(person, 10_000, rate=12.0), _loan(person, 10_000, rate=6.0)
        self.assertAlmostEqual(high.service_month(), 200.00, places=6)
        self.assertAlmostEqual(low.service_month(), 150.00, places=6)
        self.assertAlmostEqual(high.principal, 9_900, places=6)
        self.assertAlmostEqual(low.principal, 9_900, places=6)

    def test_interest_is_waived_and_principal_matched_once(self):
        """(q)(2): 100 a month against 250 of interest on both loans. The other 150 is waived, and the government
        repays 50 of the total principal."""
        _model, person = _borrower(40_000)
        loans = [_loan(person, 30_000), _loan(person, 20_000)]
        self.assertAlmostEqual(sum(loan.service_month() for loan in loans), 100.00, places=6)
        self.assertAlmostEqual(sum(loan.interest_paid_this_year for loan in loans), 100.00, places=6)
        self.assertAlmostEqual(loans[0].principal, 29_970, places=6)
        self.assertAlmostEqual(loans[1].principal, 19_980, places=6)

    def test_the_minimum_and_the_dependent_credit_count_once(self):
        _model, person = _borrower(9_000)
        self.assertAlmostEqual(sum(loan.service_month() for loan in [_loan(person), _loan(person)]), 10.00, places=6)
        _model, person = _borrower(60_000)
        person.add_child("A", birth_year=2020)
        self.assertAlmostEqual(sum(loan.service_month() for loan in [_loan(person), _loan(person)]), 200.00, places=6)

    def test_the_last_payment_is_what_is_owed_on_all_of_them(self):
        """(q)(4)(B)(iii)."""
        _model, person = _borrower(120_000)
        loans = [_loan(person, 700), _loan(person, 500)]
        # 1,000 a month: 6 of interest and 994 of principal; then the 206 left and its interest.
        self.assertAlmostEqual(sum(loan.service_month() for loan in loans), 1_000, places=6)
        self.assertAlmostEqual(sum(loan.service_month() for loan in loans), 206 * 1.005, places=6)
        self.assertEqual([loan.principal for loan in loans], [0.0, 0.0])
        self.assertEqual(sum(loan.service_month() for loan in loans), 0.0)

    def test_a_loan_without_interest(self):
        _model, person = _borrower(60_000)
        loan = _loan(person, 1_000, rate=0.0)
        self.assertAlmostEqual(loan.service_month(), 250.00, places=6)
        self.assertAlmostEqual(loan.principal, 750.00, places=6)

    def test_loans_off_the_plan_take_no_part_of_the_payment(self):
        _model, person = _borrower(60_000)
        private, standard = (
            StudentLoan(person, loan_type=loan_type, original_amount=20_000, rate_pct=6, term_years=10)
            for loan_type in (StudentLoanType.PRIVATE, StudentLoanType.FEDERAL_UNSUBSIDIZED)
        )
        plan = _loan(person, 40_000)
        level = 20_000 * 0.005 / (1 - 1.005**-120)  # 222.04
        self.assertAlmostEqual(private.service_month(), level, places=6)
        self.assertAlmostEqual(standard.service_month(), level, places=6)
        self.assertAlmostEqual(plan.service_month(), 250.00, places=6)

    def test_a_loan_in_deferment_takes_no_part_of_the_payment(self):
        _model, person = _borrower(60_000)
        deferred, repaid = _loan(person, 20_000), _loan(person, 20_000)
        deferred.in_deferment = True
        self.assertEqual(deferred.service_month(), 0.0)
        self.assertAlmostEqual(repaid.service_month(), 250.00, places=6)
        self.assertEqual((deferred.qualifying_payments, repaid.qualifying_payments), (0, 1))

    def test_each_loan_counts_its_own_payments_toward_forgiveness(self):
        """(q)(1)(E)(iii): "who has made 360 qualifying monthly payments on such loan". The payment does not fall when
        one loan is forgiven."""
        _model, person = _borrower(60_000)
        old, new = _loan(person, 20_000), _loan(person, 20_000)
        old.qualifying_payments = 359
        self.assertAlmostEqual(old.service_month() + new.service_month(), 250.00, places=6)
        self.assertEqual((old.principal, new.qualifying_payments), (0.0, 1))
        self.assertAlmostEqual(old.forgiven_amount, 19_975, places=6)
        self.assertAlmostEqual(old.service_month() + new.service_month(), 250.00, places=6)
        self.assertEqual((old.qualifying_payments, new.qualifying_payments), (360, 2))

    def test_a_loan_the_payment_does_not_reach_still_counts_it(self):
        _model, person = _borrower(40_000)
        bearing, free = _loan(person, 50_000), _loan(person, 1_000, rate=0.0)
        self.assertAlmostEqual(bearing.service_month(), 100.00, places=6)
        self.assertEqual(free.service_month(), 0.0)
        self.assertEqual((bearing.qualifying_payments, free.qualifying_payments), (1, 1))
        self.assertAlmostEqual(bearing.principal + free.principal, 50_950, places=6)

    def test_a_year_serviced_one_loan_at_a_time(self):
        _model, person = _borrower(60_000)
        loans = [_loan(person, 20_000), _loan(person, 20_000)]
        self.assertAlmostEqual(sum(loan.service_year() for loan in loans), 3_000, delta=60)


class TestRapExtraPrincipal(unittest.TestCase):
    """A borrower may pay more than the plan asks (20 U.S.C. 1087e(q)(1)(A)). The excess goes to accrued interest, then
    principal (34 CFR 685.211(a)), and counts toward the principal match: at most $50, less what reached principal."""

    def test_the_worked_figures(self):
        # 30,000 at 6%: 150.00 of interest in the first month. (AGI, extra, paid, interest paid, the balance falls by)
        for agi, extra, paid, interest, fall in (
            (20_000, 0, 16.67, 16.67, 16.67),  # 133.33 waived, 16.67 matched
            (20_000, 100, 116.67, 116.67, 50.00),  # 33.33 waived, 50 matched
            (20_000, 400, 416.67, 150.00, 266.67),  # nothing waived or matched
            (40_000, 0, 100.00, 100.00, 50.00),
            (40_000, 70, 170.00, 150.00, 50.00),  # 20 of principal, 30 matched
            (40_000, 100, 200.00, 150.00, 50.00),  # 50 of principal: no match
            (84_000, 400, 960.00, 150.00, 810.00),
        ):
            with self.subTest(agi=agi, extra=extra):
                loan = _loan(_borrower(agi)[1], 30_000, extra=extra)
                self.assertAlmostEqual(loan.service_month(), paid, places=2)
                self.assertAlmostEqual(loan.interest_paid_this_year, interest, places=2)
                self.assertAlmostEqual(30_000 - loan.principal, fall, places=2)
                self.assertEqual(loan.qualifying_payments, 1)

    def test_a_year_of_it(self):
        balances = []
        for extra in (0, 400):
            loan = _loan(_borrower(84_000)[1], 30_000, extra=extra)
            for _ in range(12):
                loan.service_month()
            balances.append(loan.principal)
        self.assertAlmostEqual(balances[0] - balances[1], 400 * (1.005**12 - 1) / 0.005, places=6)  # 4,934.22

    def test_in_simulation_the_bank_pays_it(self):
        model, person = _borrower(84_000)
        _loan(person, 30_000, extra=400)
        model.step()
        self.assertAlmostEqual(person.bank_account_balance, 100_000 - 960, places=6)

    def test_several_loans_pay_their_extras_as_one_payment(self):
        # 100 a month and 60 + 40 of extra, against 250 of interest on both: all of it is interest.
        _model, person = _borrower(40_000)
        loans = [_loan(person, 30_000, extra=60), _loan(person, 20_000, extra=40)]
        self.assertAlmostEqual(sum(loan.service_month() for loan in loans), 200.00, places=6)
        self.assertAlmostEqual(sum(loan.interest_paid_this_year for loan in loans), 200.00, places=6)
        self.assertAlmostEqual(50_000 - sum(loan.principal for loan in loans), 50.00, places=6)

    def test_each_spouse_pays_their_own(self):
        model = LifeModel(start_year=2027, end_year=2028)
        family = Family(model)
        ann, bob = (Person(family, name, age=30, retirement_age=67, spending=Spending(model, 0)) for name in "AB")
        ann.get_married(bob)
        for person in (ann, bob):
            person.agi_history[2026] = 105_000
        loans = [_loan(ann, 20_000, extra=100), _loan(bob, 20_000)]
        # 875.00 for the couple, half each.
        self.assertAlmostEqual(loans[0].service_month(), 537.50, places=6)
        self.assertAlmostEqual(loans[1].service_month(), 437.50, places=6)

    def test_the_last_payment_is_what_is_owed(self):
        loan = _loan(_borrower(84_000)[1], 800, extra=400)
        self.assertAlmostEqual(loan.service_month(), 804.00, places=6)
        self.assertEqual(loan.principal, 0.0)
        self.assertEqual(loan.service_month(), 0.0)

    def test_a_loan_in_deferment_or_repaid_adds_no_extra(self):
        _model, person = _borrower(60_000)
        deferred, repaid = _loan(person, 20_000, extra=100), _loan(person, 20_000, extra=30)
        deferred.in_deferment = True
        self.assertEqual(deferred.service_month(), 0.0)
        self.assertAlmostEqual(repaid.service_month(), 280.00, places=6)
        deferred.in_deferment, deferred.principal = False, 0.0
        self.assertAlmostEqual(repaid.service_month(), 280.00, places=6)

    def test_a_month_counts_once_toward_forgiveness(self):
        loan = _loan(_borrower(40_000)[1], 30_000, extra=100)
        loan.qualifying_payments = 358
        loan.service_month()
        self.assertEqual((loan.qualifying_payments, loan.forgiven_amount), (359, 0.0))
        loan.service_month()
        self.assertAlmostEqual(loan.forgiven_amount, 29_899.75, places=2)  # 149.75 of interest, 50.25 of principal


class TestRapSpouses(unittest.TestCase):
    """34 CFR 685.209(g)(3)(i): on a joint return each spouse's payment is multiplied by their share of the couple's
    eligible debt, and is at least $10."""

    def _couple(self, agi=105_000, separate=False):
        model = LifeModel(start_year=2027, end_year=2030)
        family = Family(model)
        couple = [
            Person(family, name, age=30, retirement_age=67, spending=Spending(model, 0)) for name in ("Ann", "Bob")
        ]
        couple[0].get_married(couple[1])
        for person in couple:
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
            person.agi_history[2026] = agi
            if separate:
                person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        return model, *couple

    def test_two_borrowers_share_the_payment_by_their_debt(self):
        for amounts, expected in (
            # 10% of 105,000 is 875.00 a month.
            ((20_000, 20_000), (437.50, 437.50)),
            ((30_000, 10_000), (656.25, 218.75)),
        ):
            with self.subTest(amounts=amounts):
                _model, ann, bob = self._couple()
                loans = [_loan(ann, amounts[0]), _loan(bob, amounts[1])]
                for loan, payment in zip(loans, expected, strict=True):
                    self.assertAlmostEqual(loan.service_month(), payment, places=6)

    def test_the_shares_are_of_the_same_balances(self):
        """Both spouses' payments are figured before either pays, so they add up to the couple's."""
        for first, second in ((0, 1), (1, 0)):
            _model, *couple = self._couple()
            loans = [_loan(couple[0], 30_000), _loan(couple[1], 10_000)]
            paid = sum(loans[i].service_month() for i in (first, second))
            self.assertAlmostEqual(paid, 875.00, places=6)

    def test_a_spouse_s_loan_on_another_plan_counts_as_debt(self):
        _model, ann, bob = self._couple()
        plan = _loan(ann, 20_000)
        StudentLoan(
            bob, loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED, original_amount=20_000, rate_pct=6, term_years=10
        )
        self.assertAlmostEqual(plan.service_month(), 437.50, places=6)

    def test_the_borrower_s_own_loan_on_another_plan_counts_as_debt(self):
        _model, ann, bob = self._couple()
        plan, other = _loan(ann, 10_000), _loan(bob, 20_000)
        StudentLoan(
            ann, loan_type=StudentLoanType.FEDERAL_SUBSIDIZED, original_amount=10_000, rate_pct=6, term_years=10
        )
        self.assertAlmostEqual(plan.service_month(), 437.50, places=6)
        self.assertAlmostEqual(other.service_month(), 437.50, places=6)

    def test_private_and_unknown_loans_are_not_eligible_debt(self):
        for loan_type in (StudentLoanType.PRIVATE, StudentLoanType.UNKNOWN):
            _model, ann, bob = self._couple()
            plan = _loan(ann, 20_000)
            StudentLoan(bob, loan_type=loan_type, original_amount=20_000, rate_pct=6, term_years=10)
            self.assertAlmostEqual(plan.service_month(), 875.00, places=6)

    def test_each_pays_at_least_the_minimum(self):
        _model, ann, bob = self._couple(agi=12_000)
        # 1% of 12,000 is 10.00 a month: half of it is under the minimum.
        loans = [_loan(ann, 20_000), _loan(bob, 20_000)]
        self.assertEqual([loan.service_month() for loan in loans], [10.0, 10.0])

    def test_the_dependent_credit_comes_before_the_share(self):
        _model, ann, bob = self._couple()
        ann.add_child("C", birth_year=2022)
        loans = [_loan(ann, 20_000), _loan(bob, 20_000)]
        # (875.00 - 50.00) / 2
        for loan in loans:
            self.assertAlmostEqual(loan.service_month(), 412.50, places=6)

    def test_separate_returns_are_not_shared(self):
        _model, ann, bob = self._couple(agi=60_000, separate=True)
        loans = [_loan(ann, 20_000), _loan(bob, 20_000)]
        for loan in loans:
            self.assertAlmostEqual(loan.service_month(), 250.00, places=6)

    def test_an_earlier_return_of_one_s_own_is_not_shared(self):
        """Married this year: last year's return has only the borrower's income, so only their debt counts."""
        model = LifeModel(start_year=2027, end_year=2028)
        family = Family(model)
        couple = [Person(family, name, age=30, retirement_age=67, spending=Spending(model, 0)) for name in "AB"]
        loans = []
        for person in couple:
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
            Job(person, company="Co", role="Analyst", salary=Salary(model, base_annual=55_000))
            loans.append(_loan(person, 40_000))
        model.step_year()
        couple[0].get_married(couple[1])
        model.step()
        agi = model.tax_returns[2027, couple[0].unique_id].agi
        self.assertAlmostEqual(loans[0].repayment._year_payment, agi * 0.05, places=6)

    def test_in_simulation_a_joint_return_is_shared(self):
        model, ann, bob = self._couple()
        loans = [_loan(ann, 30_000), _loan(bob, 10_000)]
        Job(ann, company="Co", role="Analyst", salary=Salary(model, base_annual=105_000))
        model.step()
        self.assertAlmostEqual(sum(loan.interest_paid_this_year for loan in loans), 200.00, places=6)
        self.assertAlmostEqual(sum(loan.stat_principal_payment_history[0] for loan in loans), 675.00, places=6)
        model.step_year()
        # Next year's payment is the couple's on the return they filed, by what each owes then.
        owed = [loan.principal for loan in loans]
        model.step()
        whole = 0.10 * model.tax_returns[2027].agi
        for loan, mine in zip(loans, owed, strict=True):
            self.assertAlmostEqual(loan.repayment._year_payment, whole * mine / sum(owed), places=6)

    def test_a_widowed_borrower_s_payment_is_on_their_own_income(self):
        """34 CFR 685.209(e)(1)(i)(A): for an unmarried borrower only the borrower's income is used. The last return is the
        couple's, for the year of the death or, after a death in January, for the year before."""
        for month in (1, 9):
            with self.subTest(month=month):
                model, ann, bob = self._couple()
                ann.agi_history.clear()
                bob.agi_history.clear()
                ann.add_child("C", birth_year=2022)
                loan = _loan(ann, 90_000)
                for person, pay in ((ann, 60_000), (bob, 90_000)):
                    salary = Salary(model, base_annual=pay, raise_pct=0)
                    Job(person, company=person.name, role="Analyst", salary=salary)
                model.step_year()
                self.assertAlmostEqual(loan.repayment._year_payment, 15_000 - 600, places=6)
                while model.month < month:
                    model.step()
                bob.die()
                for _ in range({1: 1, 9: 5}[month]):  # until January's payment
                    model.step()
                # 5% of 60,000, less 50 a month for the child.
                self.assertAlmostEqual(loan.repayment._year_payment, 3_000 - 600, places=6)

    def test_a_widowed_borrower_who_has_married_again(self):
        model, ann, bob = self._couple()
        cy = Person(ann.family, "Cy", age=30, retirement_age=67, spending=Spending(model, 0))
        BankAccount(cy, company="Bank", balance=0, interest_pct=0)
        loan = _loan(ann, 90_000)
        for person, pay in ((ann, 60_000), (bob, 90_000), (cy, 25_000)):
            Job(person, company=person.name, role="Analyst", salary=Salary(model, base_annual=pay, raise_pct=0))
        LifeEvents(model, [LifeEvent(2029, "Wedding", ann.get_married, cy)])
        model.step_year()
        model.step()
        bob.die()
        while model.year < 2029:
            model.step()
        model.step()
        # They will file together: 8% of 85,000.
        self.assertAlmostEqual(loan.repayment._year_payment, 0.08 * 85_000, places=6)

    def test_a_widowed_borrower_who_takes_over_the_loan_owes_the_whole_payment(self):
        model, ann, bob = self._couple()
        mine, theirs = _loan(ann, 30_000), _loan(bob, 10_000)
        for loan in (mine, theirs):
            loan.service_month()
        model.registries.student_loans.unregister(bob, theirs)
        model.registries.student_loans.register(ann, theirs)
        theirs.person = ann
        self.assertAlmostEqual(mine.service_month() + theirs.service_month(), 875.00, places=6)


class TestRapDependents(unittest.TestCase):
    """34 CFR 685.209(b)(3): the section 152 dependents claimed on the borrower's return."""

    def _payment(self, agi=60_000, spouse=False, separate=False, setup=lambda borrower, spouse: None):
        model = LifeModel(start_year=2027, end_year=2027)
        family = Family(model)
        borrower, other = (
            Person(family, name, age=45, retirement_age=67, spending=Spending(model, 0)) for name in ("Ann", "Bob")
        )
        if spouse:
            borrower.get_married(other)
        if separate:
            for person in (borrower, other):
                person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        borrower.agi_history[2026] = agi
        setup(borrower, other)
        return _loan(borrower, 40_000).service_month()

    def test_a_joint_return_s_children_are_either_spouse_s(self):
        for owner in (0, 1):
            with self.subTest(owner=owner):
                payment = self._payment(105_000, spouse=True, setup=lambda *c, i=owner: c[i].add_child("C", 2022))
                self.assertAlmostEqual(payment, 825.00, places=6)

    def test_a_separate_return_has_only_its_own(self):
        for owner, expected in ((0, 200.00), (1, 250.00)):
            with self.subTest(owner=owner):
                payment = self._payment(spouse=True, separate=True, setup=lambda *c, i=owner: c[i].add_child("C", 2022))
                self.assertAlmostEqual(payment, expected, places=6)

    def test_older_children(self):
        # A child of 18 (under 19 at the year's end) and a student of 21 are dependents; at 25 nobody's child is.
        for age, expected in ((17, 200.00), (18, 200.00), (21, 200.00), (25, 250.00)):
            with self.subTest(age=age):
                payment = self._payment(setup=lambda a, b, years=age: a.add_child("C", 2027 - years))
                self.assertAlmostEqual(payment, expected, places=6)

    def test_a_supported_parent(self):
        payment = self._payment(setup=lambda a, b: Dependent(a, "Parent", support_annual=12_000))
        self.assertAlmostEqual(payment, 200.00, places=6)
        earning = self._payment(setup=lambda a, b: Dependent(a, "Parent", gross_income_annual=30_000))
        self.assertAlmostEqual(earning, 250.00, places=6)

    def _second_year(self, change=lambda person: None, **child):
        """The second year's payment less what it would be without dependents (a twelfth, monthly)."""
        model = LifeModel(start_year=2026, end_year=2028)
        person = Person(Family(model), "Ann", age=45, retirement_age=67, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=500_000, interest_pct=0)
        Job(person, company="Co", role="Analyst", salary=Salary(model, base_annual=55_000))
        if child:
            person.add_child("C", **child)
        loan = _loan(person, 40_000)
        model.step_year()
        change(person)
        model.step()
        return loan.repayment._year_payment / 12 - 0.05 * model.tax_returns[2026].agi / 12

    def test_who_was_claimed_on_the_return_counts(self):
        # A student of 21 on the 2026 return, 22 and out of college in 2027.
        self.assertAlmostEqual(self._second_year(birth_year=2005), -50.00, places=6)
        self.assertAlmostEqual(self._second_year(), 0.00, places=6)

    def test_a_child_born_since_the_return_counts(self):
        """685.209(l)(6): the borrower can have the payment figured again for a birth."""
        self.assertAlmostEqual(self._second_year(birth_year=2027), -50.00, places=6)

    def test_a_dependent_taken_on_since_the_return_waits_for_the_next(self):
        change = lambda person: Dependent(person, "Parent", support_annual=12_000)
        self.assertAlmostEqual(self._second_year(change), 0.00, places=6)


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
