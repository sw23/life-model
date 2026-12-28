# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A student loan part way through a run, saved to a spec and loaded again, is the same loan.

A loan in deferment or on an income-driven plan falls behind the schedule it was made with: it skips payments, and its
interest can join the balance. Each loan here runs a few years, is written with ``spec_from_model`` and built again; both
models then run on, and the two loans owe the same every year.
"""

import unittest

from ..debt.terms import LoanTermsError, resolve_loan_terms
from ..spec import HouseholdSpec
from ..spec.builder import build_model
from ..spec.extract import spec_from_model

START = 2026


def _spec(**loan) -> HouseholdSpec:
    debt = {"kind": "student", "id": "loan", "original_amount": 40000, "rate_pct": 6, "term_years": 10}
    return HouseholdSpec.model_validate(
        {
            "meta": {"name": "borrower", "start_year": START, "end_year": START + 19},
            "people": [
                {
                    "id": "sam",
                    "name": "Sam",
                    "age": 25,
                    "retirement_age": 67,
                    "residency": [{"state": "TX"}],
                    "spending": {"amount_annual": 30000},
                    "jobs": [{"id": "job", "company": "Example Analytics", "salary_annual": 60000}],
                    "accounts": [{"kind": "bank", "balance": 50000}],
                    "debts": [{**debt, **loan}],
                }
            ],
        }
    )


def _loan(model):
    return model.household.people["sam"].student_loans[0]


def _saved(model) -> HouseholdSpec:
    return HouseholdSpec.model_validate(spec_from_model(model).model_dump(mode="json"))


class TestLoanRoundTrip(unittest.TestCase):
    def _same_loan(self, years_before: int, years_after: int = 8, **loan):
        """Save after ``years_before``; returns the saved debt."""
        model = build_model(_spec(**loan))
        for _ in range(years_before):
            model.step_year()
        saved = _saved(model)
        again = build_model(saved)
        for name in ("loan_amount", "principal", "origination", "payments_made"):
            self.assertEqual(getattr(_loan(again), name), getattr(_loan(model), name), name)
        if _loan(model).principal:
            self.assertEqual(_loan(again).remaining_months, _loan(model).remaining_months)
        # Saving what was loaded changes nothing.
        self.assertEqual(_saved(again).people[0].debts, saved.people[0].debts)
        for _ in range(years_after):
            model.step_year()
            again.step_year()
            self.assertAlmostEqual(_loan(again).principal, _loan(model).principal, places=4)
        return saved.people[0].debts[0]

    def test_during_and_after_a_deferment(self):
        for origination in (None, "2025-12"):
            for years in (2, 3, 4):
                with self.subTest(origination=origination, years=years):
                    self._same_loan(
                        years, loan_type="federal_unsubsidized", deferment_until=2028, origination=origination
                    )

    def test_a_subsidized_loan_still_owes_what_it_did(self):
        debt = self._same_loan(3, loan_type="federal_subsidized", deferment_until=2029, origination="2025-12")
        self.assertEqual((debt.balance, debt.schedule), (40000, "statement"))

    def test_a_deferment_with_no_end(self):
        self._same_loan(3, loan_type="private", in_deferment=True)

    def test_a_loan_entered_from_its_statement(self):
        self._same_loan(2, loan_type="private", schedule="statement", balance=45000)
        self._same_loan(2, loan_type="private", schedule="statement", balance=45000, deferment_until=2028)

    def test_an_income_driven_plan(self):
        # The plan's payment follows the last return, which a fresh start does not have: compare the loan as loaded.
        plan = {"loan_type": "federal_unsubsidized", "repayment_plan": "repayment_assistance_plan"}
        self._same_loan(4, 0, **plan, origination="2025-12")
        self._same_loan(4, 0, **plan, payments_made=60, balance=22000)

    def test_a_loan_paid_off_early_stays_paid_off(self):
        debt = self._same_loan(4, loan_type="private", origination="2025-12", extra_principal_monthly=2000)
        self.assertEqual(debt.balance, 0)

    def test_a_loan_on_schedule_keeps_its_contract(self):
        debt = self._same_loan(3, loan_type="private", origination="2025-12")
        self.assertEqual((debt.schedule, debt.payment_monthly, debt.payments_made), ("contract", None, None))


class TestSkippedPayments(unittest.TestCase):
    def _resolve(self, made, schedule):
        return resolve_loan_terms(
            rate_pct=6,
            as_of=(2030, 1),
            original_amount=40000,
            term_months=120,
            origination="2025-12",
            payments_made=made,
            current_balance=42000,
            schedule=schedule,
        )

    def test_only_a_statement_loan_may_have_skipped_payments(self):
        self.assertEqual(self._resolve(12, "statement").payments_made, 12)
        with self.assertRaisesRegex(LoanTermsError, "disagree with origination"):
            self._resolve(12, "contract")

    def test_more_payments_than_months_is_still_an_error(self):
        with self.assertRaisesRegex(LoanTermsError, "disagree with origination"):
            self._resolve(60, "statement")


if __name__ == "__main__":
    unittest.main()
