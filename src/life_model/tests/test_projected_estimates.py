# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The installments of the ``current_year`` estimates: a quarter each of 90% of the year's tax (IRC §6654(d)(1)(A) and
(B)(i)), as the year so far shows it.

The projection puts the income of the months so far on a full year. The deductions and credits belong to the same year: the
annualized method of the law, too, puts the itemized deductions of a period on a full year with the income (§6654(d)(2);
Form 2210, Schedule AI, lines 4 to 6). What comes once a year counts once, or the payments would be too low."""

import unittest
from collections.abc import Callable
from typing import ClassVar

from ..account.bank import BankAccount
from ..charity.donation import Donation
from ..config.financial_config import FinancialConfig
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments, payments_of
from ..countries.us.tax.ptc import MarketplaceCoverage
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..dependents.child import Child
from ..healthcare.medical_costs import MedicalCosts
from ..housing.home import Home, HomeExpenses, Mortgage
from ..insurance.coverage import HealthCoverage
from ..insurance.general_insurance import Insurance
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


def _model(start_month: int = 1) -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=2026, start_month=start_month, end_year=2026, config=config, checks="strict")


def _owner(model: LifeModel, profit: float, name: str = "Alex", family: Family | None = None) -> Person:
    """Somebody of 45 in Texas (no state income tax) with a business, who pays 90% of the year's tax."""
    person = Person(family or Family(model), name, 45, 90, Spending(model, 0), state="TX")
    BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
    salary = Salary(model, base_annual=profit, raise_pct=0)
    Job(person, company="Self", role="Owner", salary=salary, pay=BusinessProfit())
    us_profile(person).estimated_payments = EstimatedPayments(policy="current_year")
    return person


def _home(person: Person, loan: float = 500_000, property_tax: float = 10_000, **mortgage) -> Home:
    expenses = HomeExpenses(person.model, property_tax_annual=property_tax, property_tax_growth_pct=0)
    owed = Mortgage(original_amount=loan, current_balance=loan, term_years=30, rate_pct=6, **mortgage)
    return Home(person, "Home", 900_000, value_growth_pct=0, mortgage=owed, expenses=expenses)


def _marketplace(person: Person) -> None:
    coverage = HealthCoverage(marketplace=MarketplaceCoverage(slcsp_monthly=1_000))
    Insurance(person, company="Plan", premium_annual=12_000, coverage_amount=1_000_000, coverage=coverage)


def _student_loan(person: Person) -> None:
    StudentLoan(
        person, loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED, original_amount=30_000, rate_pct=6, term_years=10
    )


def _year(profit: float, add: Callable[[Person], object], start_month: int = 1):
    """The installments paid in the first year, and its return."""
    model = _model(start_month)
    person = _owner(model, profit)
    add(person)
    model.run()
    return [amount for _, amount in payments_of(person, 2026).estimated], us_profile(person).tax_returns[2026]


class TestTheInstallmentsOfTheYear(unittest.TestCase):
    CASES: ClassVar[dict[str, tuple[float, Callable[[Person], object], float]]] = {
        # name: profit, what the household has, how close (a loan's interest falls a little over the year)
        "nothing": (200_000, lambda p: None, 0.01),
        "a home": (200_000, _home, 8),
        "a home with mortgage insurance": (80_000, lambda p: _home(p, 600_000, pmi_monthly=300), 5),
        "medical costs": (100_000, lambda p: MedicalCosts(p, annual_cost=40_000), 0.01),
        "a gift": (200_000, lambda p: Donation(p, "Charity", 30_000), 0.01),
        "a home and a gift": (200_000, lambda p: (_home(p), Donation(p, "Charity", 30_000)), 8),
        "care": (80_000, lambda p: Child(p, "Kit", 2018, cost_annual=0, care_expenses_annual=3_000), 0.01),
        "college": (80_000, lambda p: Child(p, "Kit", 2007, cost_annual=0, college_cost_annual=4_000), 0.01),
        "marketplace": (50_000, _marketplace, 1),
        "a student loan": (60_000, _student_loan, 25),
    }

    def test_each_is_a_quarter_of_ninety_percent_of_the_tax(self):
        for start_month, due in ((1, 4), (3, 4), (7, 2)):
            for name, (profit, add, delta) in self.CASES.items():
                with self.subTest(name, start_month=start_month):
                    if name == "marketplace" and start_month == 7:
                        continue  # half a year of this income owes no tax above the credit
                    paid, filed = _year(profit, add, start_month)
                    self.assertEqual(len(paid), due - 1)  # the last is due in January
                    for installment in paid:
                        self.assertAlmostEqual(installment, 0.9 * filed.tax_for_estimates / due, delta=delta)
                    self.assertLess(filed.estimated_tax_penalty, 1)

    def test_medical_costs_by_hand(self):
        # Self-employment tax: 100,000 x 92.35% x 15.3% = 14,129.55, half of it deducted: AGI 92,935.23. Medical costs of
        # 40,000 less 7.5% of that are 33,029.86, and the business deduction is 20% of the rest: 47,924.29 is taxed, 1,240
        # on the first 12,400 and 12% above. The year's tax is 19,632.47; 90% of it in four is 4,417.31.
        # (With four months of the costs, April's went by the standard deduction: 5,311.64.)
        se_tax = 100_000 * 0.9235 * 0.153
        agi = 100_000 - se_tax / 2
        tax = 1_240 + 0.12 * (0.8 * (agi - (40_000 - 0.075 * agi)) - 12_400) + se_tax
        self.assertAlmostEqual(tax, 19_632.47, places=2)
        paid, _ = _year(100_000, lambda p: MedicalCosts(p, annual_cost=40_000))
        for installment in paid:
            self.assertAlmostEqual(installment, 0.9 * tax / 4, places=2)


class TestWhatDoesNotComeAgain(unittest.TestCase):
    """A cost that has ended is not projected: the installments are never short of the law's quarter for it."""

    def never_short(self, profit: float, add: Callable[[Person], object], delta: float = 0.01):
        paid, filed = _year(profit, add)
        due = 0.9 * filed.tax_for_estimates / 4
        for count in (1, 2, 3):
            self.assertGreaterEqual(sum(paid[:count]), count * due - delta)
        return paid, filed

    def test_college_that_ends_in_may(self):
        self.never_short(
            80_000, lambda p: Child(p, "Kit", 2004, birth_month=6, cost_annual=0, college_cost_annual=12_000)
        )

    def test_medical_costs_that_a_policy_caps_for_the_year(self):
        def capped(person: Person) -> None:
            MedicalCosts(person, annual_cost=120_000)
            coverage = HealthCoverage(oop_max_annual=30_000)
            Insurance(person, company="Plan", premium_annual=0, coverage_amount=1_000_000, coverage=coverage)

        _, filed = self.never_short(100_000, capped)
        self.assertGreater(filed.itemized_components["medical"], 0)

    def test_a_home_sold_in_the_spring(self):
        model = _model()
        person = _owner(model, 200_000)
        home = _home(person, property_tax=0)
        Donation(person, "Charity", 30_000)
        for month in range(1, 13):
            if month == 4:
                home.sell()
            model.step()
        paid = [amount for _, amount in payments_of(person, 2026).estimated]
        filed = us_profile(person).tax_returns[2026]
        for count in (1, 2, 3):
            self.assertGreaterEqual(sum(paid[:count]), count * 0.9 * filed.tax_for_estimates / 4 - 0.01)


class TestAProjectionIsARead(unittest.TestCase):
    def test_the_ledgers_and_the_costs_are_as_before(self):
        model = _model()
        person = _owner(model, 200_000)
        _home(person)
        _student_loan(person)
        for _ in range(5):
            model.step()
        unit = USFilingUnit([person], FilingStatus.SINGLE)
        before = [(e.source, e.amount) for e in person.income.entries]
        first = unit.projected_tax_for_estimates()
        self.assertEqual([(e.source, e.amount) for e in person.income.entries], before)
        self.assertEqual((unit.year_over_months, unit.looks_ahead), (1.0, False))
        self.assertEqual(unit.projected_tax_for_estimates(), first)


class TestSeparateReturns(unittest.TestCase):
    def test_a_couple_takes_the_same_deduction_on_the_same_projection(self):
        # The home is one spouse's. Both itemize or neither does (IRC §63(c)(6)), by the two returns together.
        model = _model()
        family = Family(model)
        alex, bo = _owner(model, 150_000, "Alex", family), _owner(model, 60_000, "Bo", family)
        alex.get_married(bo)
        for person in (alex, bo):
            us_profile(person).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        _home(alex)
        model.run()
        for person in (alex, bo):
            paid = [amount for _, amount in payments_of(person, 2026).estimated]
            due = 0.9 * us_profile(person).tax_returns[2026].tax_for_estimates / 4
            with self.subTest(person.name):
                for installment in paid:
                    self.assertAlmostEqual(installment, due, delta=15)


if __name__ == "__main__":
    unittest.main()
