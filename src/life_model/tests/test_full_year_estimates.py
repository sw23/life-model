# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The tax of the year before that the ``safe_harbor`` estimates go by (IRC §6654(d)(1)(B)(ii)), when the run has only a part
of that year: a run that starts mid-year, and a household saved during a run.

The law's safe harbor is the tax of a return for twelve months. A run that starts in July files its first return on six,
so the second year's payments go by a full year's figures: the income, and the costs its deductions and credits count."""

import unittest
from collections.abc import Callable

from ..account.bank import BankAccount
from ..config.financial_config import FinancialConfig
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments
from ..countries.us.tax.ptc import MarketplaceCoverage
from ..dependents.child import Child
from ..healthcare.medical_costs import MedicalCosts
from ..housing.home import Home, HomeExpenses, Mortgage
from ..insurance.coverage import HealthCoverage
from ..insurance.general_insurance import Insurance
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_household, spec_from_model
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


def _model(start_month: int, years: int = 2) -> LifeModel:
    config = FinancialConfig()
    config.apply_scenario("flat", {"economy": {"inflation": 0.0}, "healthcare": {"medical_inflation_premium": 0.0}})
    return LifeModel(start_year=2026, start_month=start_month, end_year=2025 + years, config=config, checks="strict")


def _owner(model: LifeModel, profit: float, name: str = "Alex", family: Family | None = None) -> Person:
    """Somebody of 45 in Texas (no state income tax) with a business, who pays by the safe harbor."""
    person = Person(family or Family(model), name, 45, 90, Spending(model, 0), state="TX")
    BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
    salary = Salary(model, base_annual=profit, raise_pct=0)
    Job(person, company="Self", role="Owner", salary=salary, pay=BusinessProfit())
    us_profile(person).estimated_payments = EstimatedPayments(policy="safe_harbor", prior_year_tax=0, prior_year_agi=0)
    return person


def _home(person: Person, loan: float, property_tax: float, **mortgage) -> None:
    expenses = HomeExpenses(person.model, property_tax_annual=property_tax, property_tax_growth_pct=0)
    owed = Mortgage(original_amount=loan, current_balance=loan, term_years=30, rate_pct=6, **mortgage)
    Home(person, "Home", 900_000, value_growth_pct=0, mortgage=owed, expenses=expenses)


def _paid(start_month: int, profit: float, add: Callable[[Person], object]) -> float:
    """The estimated tax of the second year of a run from ``start_month``."""
    model = _model(start_month)
    person = _owner(model, profit)
    add(person)
    model.run()
    return us_profile(person).tax_returns[2027].estimated_tax_payments


class TestAFullYearsCosts(unittest.TestCase):
    def test_medical_costs_by_hand(self):
        # Self-employment tax: 100,000 x 92.35% x 15.3% = 14,129.55, half of it deducted: AGI 92,935.23.
        # Medical costs of 40,000 a year less 7.5% of that: 33,029.86, over the standard deduction of 16,100.
        # The business deduction is 20% of the 59,905.37 left, so 47,924.29 is taxed:
        # 1,240 on the first 12,400 and 12% of the rest, 5,502.92 in all. (On six months of costs: 13,029.86 is less than
        # the standard deduction, and the tax 8,235.00.)
        se_tax = 100_000 * 0.9235 * 0.153
        agi = 100_000 - se_tax / 2
        taxable = 0.8 * (agi - (40_000 - 0.075 * agi))
        expected = 1_240 + 0.12 * (taxable - 12_400) + se_tax
        self.assertAlmostEqual(expected, 19_632.47, places=2)
        for start_month in (1, 3, 7, 10):
            with self.subTest(start_month=start_month):
                paid = _paid(start_month, 100_000, lambda p: MedicalCosts(p, annual_cost=40_000))
                self.assertAlmostEqual(paid, expected, places=2)

    def test_the_first_return_has_the_costs_of_its_own_months(self):
        model = _model(7)
        person = _owner(model, 100_000)
        MedicalCosts(person, annual_cost=40_000)
        model.step_year()
        filed = us_profile(person).tax_returns[2026]
        self.assertAlmostEqual(filed.itemized_components["medical"], 20_000 - 0.075 * filed.agi, places=2)

    def test_the_second_year_pays_what_it_pays_after_a_full_first_year(self):
        def health(person: Person) -> None:
            plan = MarketplaceCoverage(slcsp_monthly=1_000)
            Insurance(
                person,
                company="Plan",
                premium_annual=12_000,
                coverage_amount=1_000_000,
                coverage=HealthCoverage(marketplace=plan),
            )

        def plan_at_work(person: Person) -> None:
            job = Job(person, company="Co", role="R", salary=Salary(person.model, base_annual=10_000, raise_pct=0))
            Job401kAccount(job=job, pretax_contrib_pct=10)

        cases = {
            # name: profit, what the household has, how close (a loan's interest falls a little over the year)
            "nothing": (100_000, lambda p: None, 0.01),
            "a profit over the Social Security wage base": (250_000, lambda p: None, 0.01),
            "a home": (100_000, lambda p: _home(p, 500_000, 10_000), 25),
            "a home with mortgage insurance": (80_000, lambda p: _home(p, 600_000, 10_000, pmi_monthly=300), 25),
            "care": (80_000, lambda p: Child(p, "Kit", 2018, cost_annual=0, care_expenses_annual=3_000), 0.01),
            "college": (80_000, lambda p: Child(p, "Kit", 2007, cost_annual=0, college_cost_annual=4_000), 0.01),
            "marketplace": (50_000, health, 0.01),
            "saver's credit": (25_000, plan_at_work, 0.01),
        }
        for name, (profit, add, delta) in cases.items():
            with self.subTest(name):
                self.assertAlmostEqual(_paid(7, profit, add), _paid(1, profit, add), delta=delta)

    def test_a_yearly_gift_counts_once(self):
        from ..charity.donation import Donation

        def give(person: Person) -> None:
            Donation(person, "Charity", 30_000)

        self.assertAlmostEqual(_paid(7, 100_000, give), _paid(1, 100_000, give), places=2)

    def test_spouses_filing_separately_choose_for_the_full_year(self):
        """On a full year's costs both itemize, on six months' neither does."""

        def paid(start_month: int) -> list[float]:
            model = _model(start_month)
            one = _owner(model, 120_000)
            two = _owner(model, 60_000, "Blair", one.family)
            one.get_married(two)
            for spouse in (one, two):
                us_profile(spouse).filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
            _home(one, 600_000, 12_000)
            model.step_year()
            choice = us_profile(two).separate_deduction_choice  # the return's own
            self.assertTrue(choice and choice[1] == (start_month == 1))
            model.step_year()
            return [us_profile(p).tax_returns[2027].estimated_tax_payments for p in (one, two)]

        for part, full in zip(paid(7), paid(1), strict=True):
            self.assertAlmostEqual(part, full, delta=25)


class TestASavedHousehold(unittest.TestCase):
    """``prior_year_tax`` and ``prior_year_agi`` of a household saved during a run are those of its last return."""

    def _spec(self, start: str = "2026-01", profit: float = 150_000, **person) -> HouseholdSpec:
        business = {"kind": "self_employed", "business": "Shop", "net_profit_annual": profit, "growth_pct": 0}
        alex = {
            "id": "alex",
            "name": "Alex",
            "age": 46,
            "birth": "1980-01",
            "gender": "other",
            "retirement_age": 70,
            "spending": {"amount_annual": 0, "growth_pct": "economy"},
            "jobs": [business],
            "accounts": [{"kind": "bank", "company": "Bank", "balance": 400_000, "interest_pct": 0}],
            **person,
        }
        policy = {"person": "alex", "policy": "safe_harbor", "prior_year_tax": 10_000, "prior_year_agi": 60_000}
        return HouseholdSpec.model_validate(
            {
                "spec_version": 2,
                "meta": {"name": "saved", "start_year": 2026, "start": start, "end_year": 2030, "default_state": "TX"},
                "people": [alex],
                "estimated_payments": [policy],
            }
        )

    def _saved(self, spec: HouseholdSpec, months: int):
        """The household after ``months``, and the ``estimated_payments`` entry it is saved with."""
        household = build_household(spec)
        for _ in range(months):
            household.model.step()
        saved = spec_from_model(household.model)
        assert saved.estimated_payments is not None
        return household, saved, saved.estimated_payments[0]

    def test_the_payments_go_on(self):
        for start, months in (("2026-01", 12), ("2026-01", 24), ("2026-01", 15), ("2026-07", 6)):
            with self.subTest(start=start, months=months):
                running, saved, entry = self._saved(self._spec(start), months)
                year = saved.meta.start_year
                record = us_profile(running.people["alex"])
                self.assertEqual((entry.prior_year_tax, entry.prior_year_agi), record.last_year_for_estimates(year))
                loaded = build_household(saved)
                if saved.meta.start is not None:
                    continue
                for household in (running, loaded):
                    household.model.step_year()
                paid = [
                    us_profile(h.people["alex"]).tax_returns[year].estimated_tax_payments for h in (running, loaded)
                ]
                self.assertAlmostEqual(paid[1], paid[0], places=2)

    def test_the_tax_of_a_full_first_year(self):
        (*_, full), (*_, part) = self._saved(self._spec(), 12), self._saved(self._spec("2026-07"), 6)
        self.assertAlmostEqual(part.prior_year_tax, full.prior_year_tax, places=2)
        self.assertAlmostEqual(part.prior_year_agi, full.prior_year_agi, places=2)

    def test_before_the_first_return_the_entry_stays(self):
        for months in (0, 5):
            with self.subTest(months=months):
                *_, entry = self._saved(self._spec(), months)
                self.assertEqual((entry.prior_year_tax, entry.prior_year_agi), (10_000, 60_000))

    def test_a_refund_is_no_tax(self):
        kids = [{"name": name, "birth_year": 2018, "cost_override_annual": 0} for name in ("Kit", "Kim")]
        running, _, entry = self._saved(self._spec(profit=15_000, children=kids), 12)
        self.assertLess(us_profile(running.people["alex"]).tax_returns[2026].tax_for_estimates, 0)
        self.assertEqual(entry.prior_year_tax, 0)


if __name__ == "__main__":
    unittest.main()
