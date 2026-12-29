# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Table-driven amortization tests for the Loan ABC (via a concrete CarLoan subclass)."""

import unittest

from ..debt.car_loan import CarLoan
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def _person(model):
    family = Family(model)
    return Person(family, "Borrower", age=40, retirement_age=70, spending=Spending(model, 0))


class TestLoanAmortization(unittest.TestCase):
    def _make_loan(self, amount, rate, years):
        model = LifeModel(start_year=2020, end_year=2020)
        return CarLoan(_person(model), original_amount=amount, term_years=years, rate_pct=rate, name="Car")

    def test_amortizes_to_exactly_zero_and_interest_matches_closed_form(self):
        """Across several loans, the scheduled payment amortizes to $0 with closed-form interest."""
        cases = [
            (30000, 6.0, 5),
            (20000, 4.5, 4),
            (50000, 7.25, 6),
        ]
        for amount, rate, years in cases:
            with self.subTest(amount=amount, rate=rate, years=years):
                loan = self._make_loan(amount, rate, years)
                payment = loan.monthly_payment
                for _ in range(years * 12):
                    loan.make_payment(payment)
                self.assertAlmostEqual(loan.principal, 0.0, places=2)
                cumulative_interest = sum(loan.stat_interest_payment_history)
                closed_form = payment * years * 12 - amount
                self.assertLess(abs(cumulative_interest - closed_form), 1.0)

    def test_zero_interest_loan(self):
        """A 0% loan's payment is amount/term and amortizes to zero without division-by-zero."""
        loan = self._make_loan(24000, 0.0, 4)
        self.assertAlmostEqual(loan.monthly_payment, 24000 / 48, places=6)
        for _ in range(48):
            loan.make_payment(loan.monthly_payment)
        self.assertAlmostEqual(loan.principal, 0.0, places=2)

    def test_extra_principal_pays_off_and_never_negative(self):
        loan = self._make_loan(30000, 6.0, 5)
        loan.make_payment(loan.monthly_payment, extra_to_principal=1_000_000)
        self.assertEqual(loan.principal, 0.0)
        # Paying again on a zero balance is a no-op, not a negative balance.
        self.assertEqual(loan.make_payment(loan.monthly_payment), 0.0)
        self.assertEqual(loan.principal, 0.0)

    def test_negative_amortization_when_payment_below_interest(self):
        """A payment below the month's interest capitalizes the shortfall onto the balance."""
        loan = self._make_loan(30000, 12.0, 5)
        monthly_interest = loan.get_interest_amount("month")
        start = loan.principal
        loan.make_payment(0.0)
        self.assertAlmostEqual(loan.principal, start + monthly_interest, places=6)

    def test_make_yearly_payment_runs_twelve_periods(self):
        loan = self._make_loan(30000, 6.0, 5)
        loan.make_yearly_payment(loan.monthly_payment)
        self.assertEqual(len(loan.stat_interest_payment_history), 12)
        self.assertGreater(loan.interest_paid_this_year, 0)

    def test_negative_payment_raises(self):
        loan = self._make_loan(30000, 6.0, 5)
        with self.assertRaises(ValueError):
            loan.make_payment(-1.0)
        with self.assertRaises(ValueError):
            loan.make_payment(100.0, extra_to_principal=-1.0)


class TestBalanceOfALoanInProgress(unittest.TestCase):
    """A payment and the months left give the balance. $300,000 at 6% over 30 years is $1,798.65 a month; with 300 months
    to go 1,798.65 x (1 - 1.005^-300) / 0.005 = $279,162.83 is owed."""

    def _loan(self, **terms):
        return CarLoan(_person(LifeModel(start_year=2027, end_year=2027)), rate_pct=6.0, remaining_months=300, **terms)

    def test_an_original_amount_does_not_change_it(self):
        for original in ({}, {"original_amount": 300_000}):
            with self.subTest(original=original):
                loan = self._loan(payment_monthly=1798.65, **original)
                self.assertAlmostEqual(loan.principal, 279_162.83, delta=0.5)
                for _ in range(300):
                    loan.service_month()
                self.assertEqual(loan.principal, 0)

    def test_the_balance_is_at_most_the_original_amount(self):
        # 2,500 a month would repay 388,017 in 300 months: more than was borrowed, so the loan is paid off early.
        self.assertEqual(self._loan(original_amount=300_000, payment_monthly=2500).principal, 300_000)

    def test_a_new_loan(self):
        self.assertEqual(self._loan(original_amount=300_000).principal, 300_000)


if __name__ == "__main__":
    unittest.main()
