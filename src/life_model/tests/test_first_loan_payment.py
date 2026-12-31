# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A loan made in a month counts as made at the end of it: its first payment, with one month's interest, is the month
after, however the loan enters the run. The expected figures are a level-payment schedule worked out by hand:
``payment = P i / (1 - (1 + i)^-n)``, and after ``k`` payments ``P (1 + i)^k - payment ((1 + i)^k - 1) / i`` is owed."""

import unittest
from typing import ClassVar

from ..account.bank import BankAccount
from ..debt.car_loan import CarLoan
from ..debt.student_loan import StudentLoan, StudentLoanRepaymentPlan, StudentLoanType
from ..debt.terms import LoanTermsError, resolve_loan_terms
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_household, spec_from_model
from .spec_helpers import spec_of

#: $240,000 at 6% for 360 months pays $1,438.92 a month.
MORTGAGE = {"original_amount": 240_000, "rate_pct": 6, "term_years": 30, "pmi": False}
CAR = {"kind": "car", "id": "car", "original_amount": 20_000, "rate_pct": 6, "term_months": 60}


def _home(price: float = 300_000, **mortgage) -> dict:
    return {
        "kind": "home",
        "id": "house",
        "name": "House",
        "purchase_price": price,
        "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
        "mortgage": {**MORTGAGE, **mortgage},
    }


def _buy(at: str, down: float | None = 60_000, price: float = 300_000, **mortgage) -> dict:
    home = _home(price, **mortgage)
    return {"action": "buy_home", "person": "alex", "at": at, "home": home, "down_payment": down, "closing_cost_pct": 0}


def _household(start: str, end_year: int, *, debts=(), housing=(), events=()):
    person = {
        "id": "alex",
        "name": "Alex",
        "age": 40,
        "retirement_age": 70,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 0},
        "accounts": [{"kind": "bank", "id": "bank", "balance": 2_000_000, "interest_pct": 0}],
        "debts": list(debts),
        "housing": list(housing),
    }
    meta = {"name": "loans", "start_year": int(start[:4]), "start": start, "end_year": end_year}
    return build_household(spec_of({"meta": meta, "people": [person], "events": list(events)}), collect="month")


def _run_to(built, year: int, month: int):
    """Run through the end of the month."""
    while (built.model.year, built.model.month) <= (year, month):
        built.model.step()
    return built


def _paid(built, name: str) -> dict[tuple[int, int], tuple[float, float]]:
    """``{(year, month): (interest, principal)}`` of a loan's payments in the ledger."""
    paid: dict[tuple[int, int], tuple[float, float]] = {}
    for row in built.model.ledger:
        interest, principal = paid.get((row.year, row.month), (0.0, 0.0))
        if row.cause == f"interest: {name}":
            interest += row.amount
        elif row.cause == f"principal: {name}":
            principal += row.amount
        if interest or principal:
            paid[(row.year, row.month)] = (interest, principal)
    return paid


class TestALoanDatedInTheFirstMonth(unittest.TestCase):
    def test_a_car_loan_first_pays_the_month_after(self):
        built = _run_to(_household("2026-07", 2032, debts=[{**CAR, "origination": "2026-07"}]), 2032, 12)
        paid = _paid(built, "Car")
        # 60 payments of $386.66, August 2026 to July 2031; the first month's interest is 0.5% of $20,000.
        self.assertEqual((min(paid), max(paid), len(paid)), ((2026, 8), (2031, 7), 60))
        self.assertAlmostEqual(paid[(2026, 8)][0], 100.00, places=6)
        self.assertAlmostEqual(sum(paid[(2026, 8)]), 386.656031, places=5)

    def test_it_is_the_schedule_a_run_that_starts_a_month_later_has(self):
        made = _run_to(_household("2026-07", 2032, debts=[{**CAR, "origination": "2026-07"}]), 2032, 12)
        owed = _run_to(_household("2026-08", 2032, debts=[{**CAR, "origination": "2026-07"}]), 2032, 12)
        self.assertEqual(_paid(made, "Car"), _paid(owed, "Car"))

    def test_all_that_is_left_is_the_whole_term_until_it_pays(self):
        built = _household("2026-07", 2027, debts=[{**CAR, "origination": "2026-07"}])
        loan = built.items["car"]
        for month, payments, left, owed in (
            (7, 0, 60, 20_000.0),
            (8, 1, 59, 19_713.343969),
            (12, 5, 55, 18_552.315202),
        ):
            _run_to(built, 2026, month)
            with self.subTest(month=month):
                self.assertEqual((loan.payments_made, loan.remaining_months), (payments, left))
                self.assertAlmostEqual(loan.principal, owed, places=5)

    def test_a_mortgage(self):
        built = _run_to(_household("2027-03", 2027, housing=[_home(origination="2027-03")]), 2027, 12)
        self.assertEqual(min(_paid(built, "mortgage on House")), (2027, 4))
        self.assertAlmostEqual(built.items["house"].mortgage.principal, 237_806.20, places=2)

    def test_extra_principal_starts_with_the_first_payment(self):
        built = _household("2026-07", 2026, debts=[{**CAR, "origination": "2026-07", "extra_principal_monthly": 50}])
        _run_to(built, 2026, 8)
        self.assertAlmostEqual(built.items["car"].principal, 19_663.343969, places=5)

    def test_a_loan_entered_without_a_month_is_owed_already(self):
        built = _run_to(_household("2026-07", 2026, debts=[CAR]), 2026, 12)
        self.assertEqual(min(_paid(built, "Car")), (2026, 7))

    def test_a_loan_that_has_paid_is_in_progress(self):
        built = _household("2026-07", 2026, debts=[{**CAR, "origination": "2026-07", "payments_made": 1}])
        self.assertEqual(min(_paid(_run_to(built, 2026, 12), "Car")), (2026, 7))

    def test_a_loan_cannot_be_made_after_the_start(self):
        with self.assertRaisesRegex(LoanTermsError, "belongs in an event"):
            resolve_loan_terms(
                rate_pct=6, as_of=(2026, 7), original_amount=20_000, term_months=60, origination="2026-08"
            )


class TestAStudentLoanDatedInTheFirstMonth(unittest.TestCase):
    LOAN: ClassVar[dict] = {"kind": "student", "id": "loan", "original_amount": 12_000, "rate_pct": 6, "term_years": 10}

    def _loan(self, **terms):
        debt = {**self.LOAN, "loan_type": "federal_unsubsidized", "origination": "2026-10", **terms}
        return _household("2026-10", 2027, debts=[debt])

    def test_it_first_pays_the_month_after(self):
        built = _run_to(self._loan(), 2026, 12)
        self.assertEqual(sorted(_paid(built, "School")), [(2026, 11), (2026, 12)])

    def test_a_deferment_charges_no_interest_for_the_month(self):
        built = _run_to(self._loan(deferment_until=2028), 2026, 12)
        # November and December at $60 a month, capitalized at the year's end.
        self.assertAlmostEqual(built.items["loan"].principal, 12_120.0, places=6)

    def test_the_month_does_not_count_toward_forgiveness(self):
        built = _run_to(self._loan(repayment_plan="repayment_assistance_plan"), 2026, 10)
        loan = built.items["loan"]
        self.assertEqual((loan.principal, loan.qualifying_payments), (12_000, 0))
        _run_to(built, 2026, 12)
        self.assertEqual(loan.qualifying_payments, 2)

    def test_another_loan_on_the_plan_pays_without_it(self):
        """The borrower's payment is divided only between the loans that have one due."""
        plan = {**self.LOAN, "loan_type": "federal_unsubsidized", "repayment_plan": "repayment_assistance_plan"}
        old, new = {**plan, "id": "old", "origination": "2024-10"}, {**plan, "id": "new", "origination": "2026-10"}
        built = _run_to(_household("2026-10", 2026, debts=[old, new]), 2026, 10)
        # The least payment is $10 a month, all of it for the older loan.
        self.assertAlmostEqual(sum(sum(paid) for paid in _paid(built, "School").values()), 10.0, places=6)
        self.assertEqual(built.items["new"].principal, 12_000)
        self.assertEqual((built.items["old"].qualifying_payments, built.items["new"].qualifying_payments), (1, 0))


class TestAHomePurchase(unittest.TestCase):
    def test_it_owes_what_a_home_owned_a_month_later_does(self):
        owned = _run_to(_household("2027-04", 2027, housing=[_home(origination="2027-03")]), 2027, 12)
        expected = _paid(owned, "mortgage on House")
        for start in ("2027-01", "2027-03"):
            for stated in ({}, {"origination": "2027-03"}):
                with self.subTest(start=start, **stated):
                    built = _run_to(_household(start, 2027, events=[_buy("2027-03", **stated)]), 2027, 12)
                    mortgage = built.items["house"].mortgage
                    self.assertEqual(_paid(built, "mortgage on House"), expected)
                    # Nine payments, April to December.
                    self.assertAlmostEqual(mortgage.principal, 237_806.20, places=2)
                    self.assertAlmostEqual(mortgage.interest_paid_this_year, 10_756.49, places=2)
                    self.assertEqual((mortgage.payments_made, mortgage.remaining_months), (9, 351))
                    self.assertEqual(mortgage.origination, (2027, 3))
                    # The average balance the deduction's debt limit is measured with is of the same nine months.
                    self.assertEqual(
                        mortgage.average_balance_this_year, owned.items["house"].mortgage.average_balance_this_year
                    )

    def test_a_purchase_in_december_pays_nothing_that_year(self):
        built = _run_to(_household("2027-01", 2028, events=[_buy("2027-12")]), 2028, 1)
        paid = _paid(built, "mortgage on House")
        self.assertEqual(list(paid), [(2028, 1)])
        self.assertAlmostEqual(paid[(2028, 1)][0], 1_200.0, places=6)

    def test_mortgage_insurance_starts_with_the_first_payment(self):
        # 95% of the price: insured, at $100 a month.
        terms = {"original_amount": 285_000, "pmi": True, "pmi_monthly": 100}
        bought = _household("2027-01", 2027, events=[_buy("2027-03", down=15_000, **terms)])
        owned = _household("2027-04", 2027, housing=[_home(**terms, origination="2027-03")])
        for built in (bought, owned):
            _run_to(built, 2027, 12)
            months = [row.month for row in built.model.ledger if row.cause == "pmi: House"]
            self.assertEqual(months, list(range(4, 13)))

    def test_a_loan_taken_over_from_the_seller_keeps_its_schedule(self):
        # Originated in 2024-03 it has made 35 payments by the purchase; the 36th is due then. The buyer pays the price
        # less what is still owed.
        events = [_buy("2027-03", down=None, origination="2024-03")]
        built = _run_to(_household("2027-01", 2027, events=events), 2027, 3)
        self.assertEqual(list(_paid(built, "mortgage on House")), [(2027, 3)])
        self.assertEqual(built.items["house"].mortgage.payments_made, 36)

    def test_a_semiannual_quote(self):
        """5% compounded semiannually is 1.025^(1/6) - 1 a month."""
        i = 1.025 ** (1 / 6) - 1
        payment = 240_000 * i / (1 - (1 + i) ** -300)
        terms = {"rate_pct": 5, "rate_compounding": "semiannual", "term_years": 25}
        built = _household("2027-01", 2027, events=[_buy("2027-03", **terms)])
        _run_to(built, 2027, 12)
        paid = _paid(built, "mortgage on House")
        self.assertEqual(min(paid), (2027, 4))
        self.assertAlmostEqual(paid[(2027, 4)][0], 240_000 * i, places=6)
        self.assertAlmostEqual(
            built.items["house"].mortgage.principal,
            240_000 * (1 + i) ** 9 - payment * ((1 + i) ** 9 - 1) / i,
            places=5,
        )

    def test_a_saved_run_goes_on_the_same(self):
        for month in (3, 4, 12):
            with self.subTest(saved_after=month):
                built = _run_to(_household("2027-01", 2029, events=[_buy("2027-03")]), 2027, month)
                saved = spec_from_model(built.model)
                again = build_household(spec_of(saved.model_dump(mode="json")), collect="month")
                now, then = built.items["house"].mortgage, again.items["house"].mortgage
                self.assertEqual(then.origination, (2027, 3))
                self.assertEqual((then.payments_made, then.remaining_months), (now.payments_made, now.remaining_months))
                _run_to(built, 2029, 12)
                _run_to(again, 2029, 12)
                self.assertAlmostEqual(now.principal, then.principal, places=6)
                self.assertEqual(now.payments_made, then.payments_made)


class TestARefinance(unittest.TestCase):
    """The old loan was last paid the month before, so the month of the refinance has a payment."""

    def _refinance(self, at: str, **terms) -> dict:
        return {"action": "refinance", "person": "alex", "at": at, "debt": "house", "rate_pct": 6, **terms}

    def test_at_the_loans_own_rate_and_months_nothing_changes(self):
        event = _buy("2027-03")
        # 13 payments made by the end of April 2028: 347 left.
        moved = _household("2027-01", 2030, events=[event, self._refinance("2028-05", term_months=347)])
        plain = _household("2027-01", 2030, events=[event])
        paid, expected = (_paid(_run_to(built, 2030, 12), "mortgage on House") for built in (moved, plain))
        self.assertEqual(paid.keys(), expected.keys())
        for month, amounts in expected.items():
            for got, wanted in zip(paid[month], amounts, strict=True):
                self.assertAlmostEqual(got, wanted, delta=1e-9, msg=month)

    def test_in_the_month_the_loan_is_made(self):
        """The refinancing loan is made then too: neither has a month's interest to pay."""
        events = [_buy("2027-03"), self._refinance("2027-03", term_months=360)]
        built = _run_to(_household("2027-01", 2027, events=events), 2027, 12)
        self.assertEqual(min(_paid(built, "mortgage on House")), (2027, 4))
        self.assertAlmostEqual(built.items["house"].mortgage.principal, 237_806.20, places=2)

    def test_between_two_months_and_then_saved(self):
        """A run saved after a refinance whose payment is still due goes on with that payment."""
        built = _run_to(_household("2027-01", 2027, debts=[CAR]), 2027, 3)
        built.items["car"].refinance(4, term_months=48)
        again = build_household(spec_of(spec_from_model(built.model).model_dump(mode="json")), collect="month")
        for run in (built, again):
            _run_to(run, 2027, 4)
            self.assertEqual(run.items["car"].payments_made, 1)
        self.assertAlmostEqual(built.items["car"].principal, again.items["car"].principal, places=6)


class TestALoanMadeInPython(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2028)
        self.person = Person(Family(self.model), "Lee", 50, 70, Spending(self.model, base_annual=0))
        BankAccount(self.person, company="Bank", balance=500_000, interest_pct=0)
        self.loans = []

    def _car(self, **terms):
        self.loans.append(CarLoan(self.person, rate_pct=6, **terms))

    def _run(self, months: int):
        for _ in range(months):
            self.model.step()

    def test_a_new_loan_from_an_event_first_pays_the_month_after(self):
        LifeEvents(self.model, [LifeEvent(2027, "car", lambda: self._car(original_amount=20_000, term_months=60))])
        self._run(13)
        (loan,) = self.loans
        self.assertEqual((loan.principal, loan.payments_made, loan.origination), (20_000, 0, (2027, 1)))
        self._run(1)
        self.assertAlmostEqual(loan.principal, 19_713.343969, places=5)

    def test_a_loan_in_progress_from_an_event_pays_that_month(self):
        LifeEvents(self.model, [LifeEvent(2027, "car", lambda: self._car(current_balance=20_000, remaining_months=60))])
        self._run(13)
        self.assertEqual((self.loans[0].payments_made, self.loans[0].origination), (1, None))

    def test_a_home_bought_at_setup(self):
        mortgage = Mortgage(original_amount=240_000, term_years=30, rate_pct=6)
        purchase = HomePurchase(down_payment=60_000, closing_cost_pct=0)
        Home(self.person, "House", 300_000, mortgage=mortgage, expenses=HomeExpenses(self.model), purchase=purchase)
        self._run(1)
        self.assertEqual((mortgage.principal, mortgage.payments_made), (240_000, 0))
        self._run(1)
        self.assertAlmostEqual(mortgage.interest_paid_this_year, 1_200.0, places=6)

    def test_a_year_of_payments_at_once_is_twelve(self):
        for plan in StudentLoanRepaymentPlan:
            loan = StudentLoan(
                self.person,
                loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
                original_amount=12_000,
                rate_pct=6,
                term_years=10,
                origination="2026-01",
                repayment_plan=plan,
            )
            loan.service_year()
            with self.subTest(plan=plan):
                self.assertEqual(len(loan.stat_interest_payment_history), 12)


if __name__ == "__main__":
    unittest.main()
