# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import unittest
from unittest.mock import Mock

from ..account.bank import BankAccount
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestStudentLoan(unittest.TestCase):
    def setUp(self):
        """Set up test fixtures before each test method."""
        # Create a mock person with required attributes
        self.mock_person = Mock(spec=Person)
        self.mock_person.model = Mock(period=0, current_stage=None)  # not begun

        # Create a student loan for testing
        self.student_loan = StudentLoan(
            owner=self.mock_person,
            loan_type=StudentLoanType.FEDERAL_SUBSIDIZED,
            original_amount=25000.0,
            rate_pct=4.5,
            term_years=10,
            school_name="State University",
        )

    def test_init_default_values(self):
        """Test StudentLoan initialization with default values."""
        loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.PRIVATE,
            original_amount=15000.0,
            rate_pct=6.0,
            term_years=8,
            school_name="Private College",
        )

        self.assertEqual(loan.person, self.mock_person)
        self.assertEqual(loan.loan_type, StudentLoanType.PRIVATE)
        self.assertEqual(loan.loan_amount, 15000.0)
        self.assertEqual(loan.yearly_interest_rate, 6.0)
        self.assertEqual(loan.length_years, 8)
        self.assertEqual(loan.school_name, "Private College")
        self.assertEqual(loan.principal, 15000.0)  # Should default to loan_amount
        self.assertIsNotNone(loan.monthly_payment)  # Should be calculated

    def test_init_custom_values(self):
        """Test StudentLoan initialization with custom values."""
        custom_principal = 20000.0
        custom_payment = 300.0

        loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=25000.0,
            rate_pct=5.0,
            term_years=12,
            school_name="Custom University",
            current_balance=custom_principal,
            payment_monthly=custom_payment,
        )

        self.assertEqual(loan.principal, custom_principal)
        self.assertEqual(loan.monthly_payment, custom_payment)

    def test_student_loan_type_enum(self):
        """Test StudentLoanType enum values."""
        self.assertEqual(StudentLoanType.FEDERAL_SUBSIDIZED.value, "Federal Subsidized")
        self.assertEqual(StudentLoanType.FEDERAL_UNSUBSIDIZED.value, "Federal Unsubsidized")
        self.assertEqual(StudentLoanType.PRIVATE.value, "Private")
        self.assertEqual(StudentLoanType.PLUS.value, "PLUS")

    def test_get_monthly_payment(self):
        """Test monthly payment calculation."""
        # Test with known values
        loan_amount = 20000.0
        years = 10
        rate = 5.0

        loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_SUBSIDIZED,
            original_amount=loan_amount,
            rate_pct=rate,
            term_years=years,
            school_name="Test University",
        )

        # Calculate expected payment manually using loan formula
        monthly_rate = rate / (100 * 12)  # 0.004167
        num_payments = years * 12  # 120
        factor = (1 + monthly_rate) ** num_payments
        expected_payment = loan_amount * monthly_rate * factor / (factor - 1)

        self.assertAlmostEqual(loan.get_monthly_payment(), expected_payment, places=2)
        # Should also match the monthly_payment attribute
        self.assertAlmostEqual(loan.monthly_payment, expected_payment, places=2)

    def test_get_monthly_payment_zero_interest(self):
        """Test monthly payment calculation with zero interest rate."""
        loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_SUBSIDIZED,
            original_amount=24000.0,
            rate_pct=0.0,
            term_years=10,
            school_name="Zero Interest School",
        )

        # With 0% interest, payment should be loan_amount / num_payments
        expected_payment = 24000.0 / (10 * 12)  # 200.0
        self.assertEqual(loan.get_monthly_payment(), expected_payment)

    def test_make_payment_normal(self):
        """Test making a normal monthly payment."""
        initial_principal = self.student_loan.principal
        monthly_payment = self.student_loan.monthly_payment

        # Calculate expected values
        monthly_interest = (self.student_loan.yearly_interest_rate / 100) * initial_principal / 12
        expected_principal_payment = monthly_payment - monthly_interest

        total_paid = self.student_loan.make_payment(monthly_payment)

        self.assertAlmostEqual(total_paid, monthly_payment, places=2)
        self.assertAlmostEqual(self.student_loan.principal, initial_principal - expected_principal_payment, places=2)

        # Check statistics tracking
        self.assertEqual(len(self.student_loan.stat_principal_payment_history), 1)
        self.assertEqual(len(self.student_loan.stat_interest_payment_history), 1)

    def test_make_payment_with_extra_principal(self):
        """Test making a payment with extra principal."""
        initial_principal = self.student_loan.principal
        monthly_payment = self.student_loan.monthly_payment
        extra_principal = 100.0

        monthly_interest = (self.student_loan.yearly_interest_rate / 100) * initial_principal / 12
        expected_principal_payment = monthly_payment - monthly_interest + extra_principal
        expected_total_payment = monthly_payment + extra_principal

        total_paid = self.student_loan.make_payment(monthly_payment, extra_principal)

        self.assertAlmostEqual(total_paid, expected_total_payment, places=2)
        self.assertAlmostEqual(self.student_loan.principal, initial_principal - expected_principal_payment, places=2)

    def test_make_payment_exceeds_balance(self):
        """Test making a payment that exceeds the remaining balance."""
        # Set a low principal balance
        self.student_loan.principal = 50.0

        # Try to make a large payment
        large_payment = 1000.0

        total_paid = self.student_loan.make_payment(large_payment)

        # Should only pay what's needed to pay off the loan
        self.assertEqual(self.student_loan.principal, 0.0)
        self.assertLessEqual(total_paid, large_payment)

    def test_make_payment_zero_amount(self):
        """Test making a zero payment."""
        initial_principal = self.student_loan.principal

        total_paid = self.student_loan.make_payment(0.0)

        # With zero payment, no money should be paid
        self.assertEqual(total_paid, 0.0)

        # Principal should grow by the unpaid interest (negative amortization)
        monthly_interest = (self.student_loan.yearly_interest_rate / 100) * initial_principal / 12
        expected_new_principal = initial_principal + monthly_interest
        self.assertAlmostEqual(self.student_loan.principal, expected_new_principal, places=2)

    def test_make_payment_negative_amount(self):
        """Test making a negative payment should raise ValueError."""
        with self.assertRaises(ValueError) as context:
            self.student_loan.make_payment(-100.0)

        self.assertIn("cannot be negative", str(context.exception).lower())

    def test_make_payment_negative_extra_principal(self):
        """Test negative extra principal should raise ValueError."""
        with self.assertRaises(ValueError) as context:
            self.student_loan.make_payment(200.0, -50.0)

        self.assertIn("cannot be negative", str(context.exception).lower())

    def test_get_interest_amount(self):
        """Test per-period interest amount calculation (monthly default, yearly on request)."""
        expected_annual_interest = self.student_loan.principal * (self.student_loan.yearly_interest_rate / 100)
        self.assertAlmostEqual(self.student_loan.get_interest_amount(), expected_annual_interest / 12, places=6)
        self.assertAlmostEqual(self.student_loan.get_interest_amount("month"), expected_annual_interest / 12, places=6)
        self.assertAlmostEqual(self.student_loan.get_interest_amount("year"), expected_annual_interest, places=6)

    def test_repr_html(self):
        """Test HTML representation."""
        html = self.student_loan._repr_html_()

        self.assertIn("Federal Subsidized", html)
        self.assertIn("State University", html)
        self.assertIn("$25,000.00", html)  # Loan amount
        self.assertIn("4.5%", html)  # Interest rate
        self.assertIn("<ul>", html)
        self.assertIn("</ul>", html)

    def test_repr_html_escaping(self):
        """Test HTML representation with special characters."""
        loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.PRIVATE,
            original_amount=10000.0,
            rate_pct=5.0,
            term_years=10,
            school_name='Evil University & Co <script>alert("XSS")</script>',
        )
        html = loan._repr_html_()

        # Check that dangerous characters are escaped
        self.assertIn("Evil University &amp; Co", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&quot;XSS&quot;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("</script>", html)

    def test_statistics_initialization(self):
        """Test that statistics tracking lists are properly initialized."""
        self.assertEqual(self.student_loan.stat_principal_payment_history, [])
        self.assertEqual(self.student_loan.stat_interest_payment_history, [])
        self.assertEqual(self.student_loan.stat_balance_history, [])

    def test_inheritance_from_loan(self):
        """Test that StudentLoan properly inherits from Loan base class."""
        # Test that it has inherited attributes
        self.assertTrue(hasattr(self.student_loan, "stat_principal_payment_history"))
        self.assertTrue(hasattr(self.student_loan, "stat_interest_payment_history"))
        self.assertTrue(hasattr(self.student_loan, "stat_balance_history"))

        # Test that it has inherited methods
        self.assertTrue(hasattr(self.student_loan, "get_interest_amount"))
        self.assertTrue(hasattr(self.student_loan, "step"))
        self.assertTrue(hasattr(self.student_loan, "calculate_monthly_payment"))

    def test_multiple_payments(self):
        """Test making multiple payments over time."""
        initial_principal = self.student_loan.principal
        monthly_payment = self.student_loan.monthly_payment

        # Make 12 payments
        for _ in range(12):
            self.student_loan.make_payment(monthly_payment)

        # Principal should have decreased
        self.assertLess(self.student_loan.principal, initial_principal)

        # Should have 12 payment records
        self.assertEqual(len(self.student_loan.stat_principal_payment_history), 12)
        self.assertEqual(len(self.student_loan.stat_interest_payment_history), 12)

    def test_edge_case_high_interest_rate(self):
        """Test with extremely high interest rate."""
        high_rate_loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.PRIVATE,
            original_amount=10000.0,
            rate_pct=25.0,  # 25% APR
            term_years=5,
            school_name="Expensive School",
        )

        monthly_interest = (25.0 / 100) * 10000.0 / 12
        self.assertGreater(monthly_interest, 0)
        self.assertGreater(high_rate_loan.monthly_payment, monthly_interest)

    def test_edge_case_short_term_loan(self):
        """Test with very short loan term."""
        short_loan = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_SUBSIDIZED,
            original_amount=5000.0,
            rate_pct=3.0,
            term_years=1,  # 1 year
            school_name="Quick Degree",
        )

        # Payment should be higher for shorter term
        self.assertGreater(short_loan.monthly_payment, self.student_loan.monthly_payment)

    def test_loan_types_with_different_scenarios(self):
        """Test different loan types with realistic scenarios."""
        # Federal Subsidized (typically lower rates, same amount for fair comparison)
        fed_sub = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_SUBSIDIZED,
            original_amount=15000.0,  # Same amount for comparison
            rate_pct=3.73,  # 2023-2024 rate
            term_years=10,
            school_name="Public University",
        )

        # Federal Unsubsidized (slightly higher rates, same amount)
        fed_unsub = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=15000.0,  # Same amount for comparison
            rate_pct=5.28,  # 2023-2024 rate
            term_years=10,
            school_name="Public University",
        )

        # Private loan (typically highest rates, same amount)
        private = StudentLoan(
            self.mock_person,
            loan_type=StudentLoanType.PRIVATE,
            original_amount=15000.0,  # Same amount for comparison
            rate_pct=8.5,  # Higher private rate
            term_years=10,
            school_name="Private University",
        )

        # Verify payment amounts make sense relative to rates
        # With same loan amounts and terms, higher rates should mean higher payments
        self.assertLess(fed_sub.monthly_payment, fed_unsub.monthly_payment)
        self.assertLess(fed_unsub.monthly_payment, private.monthly_payment)

        # Test that all loan types are properly created
        self.assertEqual(fed_sub.loan_type, StudentLoanType.FEDERAL_SUBSIDIZED)
        self.assertEqual(fed_unsub.loan_type, StudentLoanType.FEDERAL_UNSUBSIDIZED)
        self.assertEqual(private.loan_type, StudentLoanType.PRIVATE)


class TestTheBorrowersDeath(unittest.TestCase):
    """A federal loan is discharged (20 U.S.C. 1087(a)(1), 34 CFR 685.212(a)). Nothing discharges a private one: it is a
    debt of the estate."""

    def _after_death(self, **loan):
        model = LifeModel(start_year=2027, end_year=2028, checks="strict")
        family = Family(model)
        ann, bob = (Person(family, name, age=40, retirement_age=70, spending=Spending(model, 0)) for name in "AB")
        for person in (ann, bob):
            BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
        ann.get_married(bob)
        loan = StudentLoan(ann, rate_pct=6, term_years=10, original_amount=50_000, **loan)
        model.step()
        ann.die()
        paid = len(loan.stat_interest_payment_history)
        model.run()
        return ann, bob, loan, len(loan.stat_interest_payment_history) - paid

    def test_a_federal_loan_is_discharged(self):
        for loan_type in (
            StudentLoanType.FEDERAL_SUBSIDIZED,
            StudentLoanType.FEDERAL_UNSUBSIDIZED,
            StudentLoanType.PLUS,
        ):
            for deferred in (False, True):
                with self.subTest(loan_type=loan_type, deferred=deferred):
                    _ann, bob, loan, paid = self._after_death(loan_type=loan_type, in_deferment=deferred)
                    self.assertEqual((loan.principal, loan.deferred_interest, paid), (0, 0, 0))
                    self.assertEqual(bob.model.tax_returns[2027].agi, 0)
                    self.assertGreaterEqual(bob.bank_account_balance, 99_000)
                    messages = [e.message for e in bob.model.event_log.list]
                    self.assertEqual(sum("discharged at death" in m for m in messages), 1)

    def test_any_other_loan_passes_to_the_heir(self):
        for loan_type in (StudentLoanType.PRIVATE, StudentLoanType.UNKNOWN):
            with self.subTest(loan_type=loan_type):
                _, bob, loan, paid = self._after_death(loan_type=loan_type)
                self.assertIs(loan.person, bob)
                self.assertGreaterEqual(paid, 22)


if __name__ == "__main__":
    unittest.main()
