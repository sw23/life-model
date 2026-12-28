# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A debt is one thing holding parts: what its balance costs, how it is repaid, and the home that secures it."""

import unittest
from datetime import date
from decimal import Decimal

from ..base_classes import Loan
from ..debt.base import Debt
from ..debt.bridge import DatedBridgeLine
from ..debt.car_loan import CarLoan
from ..debt.credit_card import CreditCard, RevolvingDebt
from ..debt.heloc import HomeEquityLine
from ..debt.interest import ActualDaysInterest, MonthlyInterest
from ..debt.lien import EquityLien, HomeLien, PurchaseLien
from ..debt.repayment import Amortizing, DatedRepayment, PaymentStrategy, Revolving
from ..debt.student_loan import RepaymentAssistance, StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..debt.terms import mortgage_rate_on_monthly_basis
from ..housing.home import Home, HomeExpenses, Mortgage
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class DebtPartsCase(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2030)
        self.person = Person(Family(self.model), "Alex", 40, 65, Spending(self.model, base_annual=0), state="TX")
        self.home = Home(
            self.person,
            name="Home",
            purchase_price=400_000,
            value_growth_pct=0,
            down_payment=0,
            mortgage=Mortgage(original_amount=300_000, term_years=30, rate_pct=6),
            expenses=HomeExpenses(self.model),
        )

    def bridge(self, **kwargs) -> DatedBridgeLine:
        opening = {"drawn_principal": 10_000, "accrued_through": date(2026, 1, 1)}
        return DatedBridgeLine(self.person, home=self.home, credit_limit=50_000, rate_pct=7.3, **{**opening, **kwargs})

    def student_loan(self, plan=StudentLoanRepaymentPlan.STANDARD) -> StudentLoan:
        return StudentLoan(
            self.person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=30_000,
            rate_pct=5,
            term_years=10,
            repayment_plan=plan,
        )

    def debts(self) -> dict[str, Debt]:
        return {
            "mortgage": self.home.mortgage,
            "car": CarLoan(self.person, original_amount=20_000, term_years=5, rate_pct=6),
            "student": self.student_loan(),
            "card": CreditCard(self.person, name="Card", credit_limit=9_000, balance=5_000, rate_pct=20),
            "heloc": HomeEquityLine(self.person, home=self.home, credit_limit=50_000, balance=8_000, rate_pct=8),
            "bridge": self.bridge(interest_mode="monthly_interest"),
        }


class TestEachDebtChoosesItsParts(DebtPartsCase):
    def test_the_parts_of_each_kind(self):
        expected = {
            "mortgage": (MonthlyInterest, Amortizing, PurchaseLien),
            "car": (MonthlyInterest, Amortizing, None),
            "student": (MonthlyInterest, Amortizing, None),
            "card": (MonthlyInterest, Revolving, None),
            "heloc": (MonthlyInterest, Revolving, EquityLien),
            "bridge": (ActualDaysInterest, DatedRepayment, HomeLien),
        }
        for kind, debt in self.debts().items():
            with self.subTest(kind=kind):
                interest, repayment, lien = expected[kind]
                self.assertIs(type(debt.interest), interest)
                self.assertIs(type(debt.repayment), repayment)
                self.assertIs(debt.repayment.debt, debt)
                self.assertIs(type(debt.lien) if debt.lien else None, lien)
                if debt.lien:
                    self.assertIs(debt.lien.debt, debt)
                    self.assertIs(debt.home, self.home)

    def test_a_bridge_is_not_a_revolving_line(self):
        self.assertFalse(issubclass(DatedBridgeLine, RevolvingDebt))
        self.assertFalse(issubclass(DatedBridgeLine, Loan))
        for name in ("charge", "payment_strategy", "improvement_balance", "get_minimum_payment"):
            self.assertFalse(hasattr(DatedBridgeLine, name), name)

    def test_the_debt_reads_and_sets_what_its_parts_hold(self):
        loan = self.debts()["car"]
        loan.monthly_payment = 500
        loan.repayment.payments_made = 7
        loan.yearly_interest_rate = 4
        self.assertEqual(loan.repayment.monthly_payment, 500)
        self.assertEqual((loan.payments_made, loan.remaining_months), (7, 53))
        self.assertEqual(loan.interest.rate_pct, 4)

    def test_new_parts_make_a_new_kind_without_a_new_class(self):
        # Interest by the month, a fixed payment, secured by a home that does not say what it bought.
        debt = Debt(self.person)
        debt.principal = 12_000.0
        debt.interest = MonthlyInterest(12)
        debt.repayment = Revolving(PaymentStrategy.FIXED, 1_000, 2, 25).attach(debt)
        debt.lien = HomeLien(self.home).attach(debt)
        self.assertEqual(debt.service_month(), 1_000)
        self.assertAlmostEqual(debt.principal, 11_120)
        self.assertAlmostEqual(debt.interest_paid_this_year, 120)
        self.assertEqual(debt.lien.average_balance_this_year, 12_000)
        self.assertEqual(debt.lien.pay_off("sale", when=date(2026, 1, 31)), 11_120)
        self.assertEqual(debt.principal, 0)


class TestInterest(unittest.TestCase):
    def test_a_semiannual_quote_is_kept_beside_its_monthly_rate(self):
        interest = MonthlyInterest(5, "semiannual")
        self.assertEqual(interest.quoted_rate_pct, 5)
        self.assertEqual(interest.rate_pct, mortgage_rate_on_monthly_basis(5, "semiannual"))
        self.assertAlmostEqual((1 + interest.on(1.0)) ** 6, 1.025)
        with self.assertRaisesRegex(ValueError, "Unknown period"):
            interest.on(1.0, "week")

    def test_actual_days_accrue_capitalize_and_clear(self):
        interest = ActualDaysInterest(7.3, mode="compound_monthly", accrued_through=date(2026, 1, 1))
        principal = Decimal(10_000)
        self.assertEqual(interest.accrue(principal, date(2026, 1, 11)), Decimal("20.00"))
        self.assertEqual(interest.accrue(principal, date(2026, 1, 11)), 0)
        interest.capitalize()
        self.assertEqual((interest.capitalized, interest.accrued), (20, 0))
        self.assertEqual(interest.accrued_at(principal, date(2026, 1, 21)), Decimal("20.04"))
        with self.assertRaisesRegex(ValueError, "cannot precede"):
            interest.accrue(principal, date(2026, 1, 10))
        interest.clear()
        self.assertEqual((interest.owed, interest.accrued_through), (0, None))


class TestServicing(DebtPartsCase):
    def test_every_kind_can_be_serviced_for_a_year(self):
        for kind, debt in self.debts().items():
            with self.subTest(kind=kind):
                before = debt.principal
                paid = debt.service_year()
                self.assertGreater(paid, 0)
                self.assertGreater(debt.interest_paid_this_year, 0)
                self.assertAlmostEqual(debt.principal, before - (paid - debt.interest_paid_this_year), places=6)

    def test_the_debt_service_reports_a_bridge_with_the_rest(self):
        self.debts()
        lines = self.person.debt_service.service_year_detail()
        self.assertEqual(len(lines), 5)
        debt, paid, interest, before, after = lines[-1]
        self.assertIsInstance(debt, DatedBridgeLine)
        self.assertEqual((paid, interest, before, after), (62.0, 62.0, 10_000, 10_000))

    def test_a_bridge_says_it_is_repaid_on_a_date(self):
        for mode in ("simple", "compound_monthly"):
            bridge = self.bridge(interest_mode=mode)
            self.assertEqual((bridge.monthly_payment, bridge.service_month()), (0, 0))
        with self.assertRaisesRegex(ValueError, "repaid on a date"):
            bridge.make_payment(100)

    def test_the_repayment_assistance_plan_is_a_repayment(self):
        loan = self.student_loan(StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN)
        standard = self.student_loan()
        self.assertIsInstance(loan.repayment, RepaymentAssistance)
        self.assertIs(standard.repayment_plan, StudentLoanRepaymentPlan.STANDARD)
        # The plan sits over the loan's own schedule, and a refinance restarts the schedule under the same plan.
        self.assertEqual(loan.monthly_payment, standard.monthly_payment)
        loan.refinance(4, term_months=60)
        self.assertIs(loan.repayment_plan, StudentLoanRepaymentPlan.REPAYMENT_ASSISTANCE_PLAN)
        self.assertEqual((loan.term_months, loan.qualifying_payments), (60, 0))
        self.assertEqual(loan.service_month(), loan.rap_annual_payment() / 12)
        self.assertEqual(loan.qualifying_payments, 1)


class TestLiens(DebtPartsCase):
    def test_a_line_s_improvements_fall_with_the_balance(self):
        line = HomeEquityLine(
            self.person, home=self.home, credit_limit=50_000, balance=10_000, improvement_balance=4_000, rate_pct=0
        )
        line.make_payment(5_000)
        self.assertEqual(line.improvement_balance, 2_000)
        self.assertEqual(line.acquisition_split("US"), (2_000, 0))

    def test_only_a_lien_that_tracks_what_the_money_bought_can_be_home_debt(self):
        self.assertTrue(PurchaseLien.tracks_use and EquityLien.tracks_use)
        self.assertFalse(HomeLien.tracks_use)
        self.assertEqual(self.bridge().lien.acquisition_split("US"), (0, 0))

    def test_a_sale_pays_off_everything_the_home_secures(self):
        mortgage = self.home.mortgage
        debts = self.debts()
        secured = [debts["mortgage"], debts["heloc"], debts["bridge"]]
        owed = sum(debt.payoff_amount(date(2026, 1, 11)) for debt in secured)
        # Ten days on the bridge at 7.3% are 20.00.
        self.assertAlmostEqual(owed, 300_000 + 8_000 + 10_020)
        net = self.home.sell(0, when=date(2026, 1, 11))
        self.assertAlmostEqual(net, 400_000 - owed)
        self.assertEqual([debt.principal for debt in secured], [0, 0, 0])
        self.assertEqual((debts["heloc"].credit_limit, debts["bridge"].credit_limit), (0, 0))
        self.assertEqual(mortgage.principal_paid_this_year, 300_000)
        self.assertEqual(self.model.registries.mortgages.get_items(self.person), [])


if __name__ == "__main__":
    unittest.main()
