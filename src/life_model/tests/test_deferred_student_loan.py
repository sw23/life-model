# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A student loan in deferment: the interest that joins the balance at the year's end is in the ledger, so money is
conserved over the year and over December."""

import unittest

from ..account.bank import BankAccount
from ..checks import assert_conservation
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..ledger import FlowKind, account_label
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .spec_helpers import fixture_config
from .stub_countries import register_stub_countries, stub_fx_config


class TestDeferredInterestIsPosted(unittest.TestCase):
    def _loan(self, loan_type: StudentLoanType, **terms) -> StudentLoan:
        model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict", config=fixture_config())
        person = Person(Family(model), "Alex", 30, 65, Spending(model, base_annual=20000))
        BankAccount(person, company="Bank", balance=50000, interest_pct=0)
        Job(person, company="Acme", salary=Salary(model, base_annual=60000))
        terms = {"original_amount": 40000, "rate_pct": 6, "term_years": 10, "deferment_until": 2027, **terms}
        loan = StudentLoan(person, loan_type=loan_type, **terms)
        model.run()
        return loan

    def _capitalized(self, loan: StudentLoan) -> list:
        label = account_label(loan)
        return [
            entry
            for entry in loan.model.ledger.entries
            if entry.from_account == label and entry.kind == FlowKind.DEBT_SERVICE.value
        ]

    def test_each_december_posts_the_interest_that_joins_the_balance(self):
        for loan_type in (StudentLoanType.PRIVATE, StudentLoanType.UNKNOWN, StudentLoanType.FEDERAL_UNSUBSIDIZED):
            with self.subTest(loan_type=loan_type):
                loan = self._loan(loan_type)
                assert_conservation(loan.model, monthly=True)
                entries = self._capitalized(loan)
                # A year at 6% simple on 40,000, then on 42,400; the first payment is in January 2028.
                self.assertEqual([(e.year, e.month) for e in entries], [(2026, 12), (2027, 12)])
                self.assertAlmostEqual(entries[0].amount, 2400.0)
                self.assertAlmostEqual(entries[1].amount, 2544.0)
                self.assertEqual({e.sink for e in entries}, {"interest capitalized: School"})
                self.assertAlmostEqual(loan.stat_balance_history[0], 42400.0)
                self.assertAlmostEqual(loan.stat_balance_history[1], 44944.0)

    def test_the_government_pays_a_subsidized_loans_interest(self):
        loan = self._loan(StudentLoanType.FEDERAL_SUBSIDIZED)
        self.assertEqual(self._capitalized(loan), [])
        self.assertEqual(loan.stat_balance_history[:2], [40000, 40000])

    def test_a_loan_in_repayment_posts_none(self):
        self.assertEqual(self._capitalized(self._loan(StudentLoanType.PRIVATE, deferment_until=None)), [])

    def test_a_loan_in_a_second_currency_conserves_in_each(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_fx_config())
        person = Person(Family(model), "Rae", 30, 65, Spending(model, base_annual=6000), country="ZZ")
        BankAccount(person, company="ZZ Bank", balance=50000, interest_pct=0, currency="ZZD")
        loan = StudentLoan(
            person, loan_type=StudentLoanType.PRIVATE, original_amount=1000, rate_pct=6, term_years=10,
            deferment_until=2026,
        )  # fmt: skip
        model.run()
        self.assertEqual([(e.year, e.currency) for e in self._capitalized(loan)], [(2026, loan.currency)])


if __name__ == "__main__":
    unittest.main()
