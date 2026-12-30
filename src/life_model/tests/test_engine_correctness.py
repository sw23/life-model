# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Regression tests for core simulation engine correctness.

Each test pins one money-flow rule (collection timing, retirement crossing, married housing, debts paid
once, per-unit taxes, conservation, construction-order independence). Dollar assertions are derived from
the library's own tax/housing helpers (not hardcoded constants) so they remain valid as financial data is
refreshed.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus, get_federal_standard_deduction
from ..countries.us.tax.tax import compute_taxes, get_income_taxes_due
from ..countries.us.tax_unit import TaxUnit
from ..housing.home import Home, HomeExpenses, Mortgage
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary


def _make_home(person, purchase_price=400000, mortgage_rate=4.5, appreciation=0.0):
    mortgage = Mortgage(original_amount=300000, start_year=2020, term_years=30, rate_pct=mortgage_rate)
    expenses = HomeExpenses(
        model=person.model,
        property_tax_pct=1.0,
        insurance_pct=0.0,
        maintenance_annual=1000,
        maintenance_growth_pct=0.0,
        improvement_annual=0,
        improvement_growth_pct=0.0,
        hoa_annual=0,
        hoa_growth_pct=0.0,
    )
    return Home(
        owner=person,
        name="Test House",
        purchase_price=purchase_price,
        value_growth_pct=appreciation,
        mortgage=mortgage,
        expenses=expenses,
    )


class TestDataCollectorTiming(unittest.TestCase):
    """Collect after stages; row Year=Y holds year-Y flows; final year collected."""

    def test_year_semantics_and_flows(self):
        model = LifeModel(start_year=2020, end_year=2022)
        family = Family(model)
        person = Person(family, "Ann", age=40, retirement_age=70, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        Job(person, company="Co", role="Dev", salary=Salary(model=model, base_annual=40000))

        model.run()

        # Inclusive year range: 2020..2022 -> 3 simulated years
        self.assertEqual(model.simulated_years, [2020, 2021, 2022])
        df = model.datacollector.get_model_vars_dataframe()
        self.assertEqual(len(df), 3)
        # First row is year 2020 and already contains that year's income (not an all-zero row).
        self.assertEqual(df.iloc[0]["Year"], 2020)
        self.assertEqual(df.iloc[0]["Income"], 40000)
        # Final simulated year is present.
        self.assertEqual(df.iloc[-1]["Year"], 2022)


class TestRunningFlag(unittest.TestCase):
    """Interactive drivers stop at end_year: running clears and stepping past end is a no-op."""

    def test_running_clears_at_end_year_and_step_is_noop(self):
        model = LifeModel(start_year=2020, end_year=2022)
        family = Family(model)
        Person(family, "Ann", age=40, retirement_age=70, spending=Spending(model, 0))

        self.assertTrue(model.running)

        # Step through the inclusive range; running stays true until the final year is simulated.
        model.step_year()  # 2020
        self.assertTrue(model.running)
        model.step_year()  # 2021
        self.assertTrue(model.running)
        model.step_year()  # 2022 (final year)
        self.assertFalse(model.running)

        # Stepping past the end is a no-op: no extra year is collected and year doesn't advance.
        self.assertEqual(model.simulated_years, [2020, 2021, 2022])
        year_after_end = model.year
        model.step_year()
        self.assertEqual(model.simulated_years, [2020, 2021, 2022])
        self.assertEqual(model.year, year_after_end)
        self.assertFalse(model.running)

    def test_one_time_expense_spent_and_increase_deferred(self):
        model = LifeModel(start_year=2020, end_year=2022)
        family = Family(model)
        spending = Spending(model, base_annual=10000, growth_pct=10)
        person = Person(family, "Bo", age=40, retirement_age=70, spending=spending)
        BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0)

        spending.add_expense(5000)  # added before the sim runs
        model.step_year()  # year 1
        self.assertEqual(person.stat_money_spent, 15000)  # base + one-time, increase not yet applied

        model.step_year()  # year 2
        self.assertEqual(person.stat_money_spent, 11000)  # base grew 10%, one-time cleared


class TestRetirementCrossing(unittest.TestCase):
    """Non-integer retirement age must still trigger retirement (crossing detection)."""

    def test_non_integer_retirement_age_triggers(self):
        model = LifeModel(start_year=2020, end_year=2030)
        family = Family(model)
        # Ages are exact. Born January 1956, Cy reaches 65.5 in July 2021.
        person = Person(family, "Cy", age=64, retirement_age=65.5, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=100000, interest_pct=0)
        job = Job(person, company="Co", role="Dev", salary=Salary(model=model, base_annual=50000))

        model.step_year()  # age 64 -> below 65.5, still working
        self.assertEqual(person.age_in(2020), 64)
        self.assertFalse(job.retired)

        model.step_year()  # age 65 -> crosses 65.5 in July, retires after July's paycheck
        self.assertEqual(person.age_in(2021), 65)
        self.assertTrue(job.retired)
        self.assertEqual(person.get_period_at_age(65.5), (2021, 7))
        self.assertAlmostEqual(job.stat_gross_income, 50000 * 7 / 12, places=2)


class TestMarriedHousing(unittest.TestCase):
    """Married couples must actually pay housing; a mortgage only amortizes when cash is paid."""

    def test_married_couple_pays_housing_and_amortizes_with_cash(self):
        model = LifeModel(start_year=2020, end_year=2021)
        family = Family(model)
        a = Person(family, "Dana", age=40, retirement_age=70, spending=Spending(model, 0))
        b = Person(family, "Evan", age=40, retirement_age=70, spending=Spending(model, 0))
        a.get_married(b)
        bank = BankAccount(a, company="Bank", balance=1_000_000, interest_pct=0)
        home = _make_home(a)

        # Capture the year's housing figures before the step (no income -> no taxes).
        home_expenses = home.expenses.get_yearly_spending()
        principal_before = home.mortgage.principal
        bank_before = bank.balance

        model.step_year()

        # The mortgage amortizes monthly: principal drops by the actual principal paid and cash
        # equal to (principal + interest) paid this year leaves the bank, plus home expenses.
        principal_paid = principal_before - home.mortgage.principal
        mortgage_cash = principal_paid + home.mortgage.interest_paid_this_year
        total_housing = home_expenses + mortgage_cash

        # Cash actually left the bank for the full housing cost (married couple pays housing).
        self.assertAlmostEqual(bank.balance, bank_before - total_housing, places=2)
        # The mortgage amortized with cash (principal genuinely fell).
        self.assertGreater(principal_paid, 0)


class TestFamilyDebtPaidOnce(unittest.TestCase):
    """A family member's debt must be paid exactly once, not doubled."""

    def _married_with_debt(self, debt_rate: float):
        from ..config.financial_config import FinancialConfig

        config = FinancialConfig()
        config.apply_scenario("debt", {"debt": {"unpaid_balance_interest_rate": debt_rate}})
        model = LifeModel(start_year=2020, end_year=2021, config=config)
        family = Family(model)
        a = Person(family, "Fay", age=40, retirement_age=70, spending=Spending(model, 0))
        b = Person(family, "Gil", age=40, retirement_age=70, spending=Spending(model, 0))
        a.get_married(b)
        bank = BankAccount(a, company="Bank", balance=100000, interest_pct=0)
        b.debt = 10000
        return model, a, b, bank

    def test_member_debt_paid_once(self):
        # Interest-free carry isolates the paid-once property (interest is covered below).
        model, a, b, bank = self._married_with_debt(debt_rate=0.0)

        model.step_year()

        self.assertEqual(bank.balance, 90000)  # withdrawn once, not twice
        self.assertEqual(a.debt, 0)
        self.assertEqual(b.debt, 0)

    def test_carried_debt_accrues_a_year_of_interest(self):
        """Unpaid bills are a real liability, repaid with interest. Bills
        are paid monthly, so the carried debt is repaid in January with a month of interest."""
        model, _a, b, bank = self._married_with_debt(debt_rate=18.0)

        model.step_year()

        self.assertAlmostEqual(bank.balance, 100000 - 10000 * (1 + 0.18 / 12), places=6)
        self.assertAlmostEqual(b.stat_interest_paid, 10000 * 0.18 / 12, places=6)
        self.assertEqual(b.debt, 0)


class TestMixedFilingUnits(unittest.TestCase):
    """A family with mixed filing statuses is taxed per filing unit (not zero / not double)."""

    def test_single_and_married_units_taxed_correctly(self):
        model = LifeModel(start_year=2020, end_year=2021)
        family = Family(model)
        a = Person(family, "Single A", age=40, retirement_age=70, spending=Spending(model, 0))
        b = Person(family, "Spouse B", age=40, retirement_age=70, spending=Spending(model, 0))
        c = Person(family, "Spouse C", age=40, retirement_age=70, spending=Spending(model, 0))
        b.get_married(c)
        for p in (a, b, c):
            BankAccount(p, company="Bank", balance=500000, interest_pct=0)
        Job(a, company="Co", role="Dev", salary=Salary(model=model, base_annual=60000))
        Job(b, company="Co", role="Dev", salary=Salary(model=model, base_annual=70000))
        Job(c, company="Co", role="Dev", salary=Salary(model=model, base_annual=80000))

        # Two tax units: {A} single, {B, C} married-filing-jointly.
        units = TaxUnit.build_units(family)
        self.assertEqual(len(units), 2)

        model.step_year()

        # The 2020 return uses that year's tax parameters (year table, projection rule).
        year_config = model.config_for_year(2020)
        tax_a = get_income_taxes_due(
            60000,
            get_federal_standard_deduction(FilingStatus.SINGLE, year_config),
            FilingStatus.SINGLE,
            year_config,
        ).total
        # The couple's FICA is per person (each spouse's own wage base), not on the combined wage.
        tax_bc = compute_taxes(
            150000,
            get_federal_standard_deduction(FilingStatus.MARRIED_FILING_JOINTLY, year_config),
            FilingStatus.MARRIED_FILING_JOINTLY,
            [70000, 80000],
            year_config,
        ).total

        total_taxes = sum(p.stat_taxes_paid for p in (a, b, c))
        self.assertGreater(total_taxes, 0)
        self.assertAlmostEqual(total_taxes, tax_a + tax_bc, places=2)


class TestGetMarriedMergesFamilies(unittest.TestCase):
    """Marrying two people in different families merges them into one."""

    def test_marriage_merges_separate_families(self):
        model = LifeModel(start_year=2020, end_year=2021)
        fam_a = Family(model)
        fam_b = Family(model)
        a = Person(fam_a, "Hal", age=40, retirement_age=70, spending=Spending(model, 0))
        b = Person(fam_b, "Ivy", age=40, retirement_age=70, spending=Spending(model, 0))

        a.get_married(b)

        self.assertIs(b.family, fam_a)
        self.assertIn(b, fam_a.members)
        self.assertEqual(fam_b.members, [])
        self.assertEqual(len(TaxUnit.build_units(fam_a)), 1)


class TestMoneyConservation(unittest.TestCase):
    """Acceptance: cash conservation for a married couple with a mortgage, year by year."""

    def test_bank_conservation_year_by_year(self):
        model = LifeModel(start_year=2020, end_year=2025)
        family = Family(model)
        a = Person(family, "Jo", age=40, retirement_age=70, spending=Spending(model, base_annual=20000))
        b = Person(family, "Kai", age=40, retirement_age=70, spending=Spending(model, base_annual=0))
        a.get_married(b)
        bank = BankAccount(a, company="Bank", balance=1_000_000, interest_pct=0)
        _make_home(a, appreciation=5.0)
        Job(a, company="Co", role="Dev", salary=Salary(model=model, base_annual=120000))

        for _ in model.get_year_range():
            bank_before = bank.balance
            model.step_year()
            # Pull the year's flows from the collected frame (row for the year just simulated).
            row = model.datacollector.get_model_vars_dataframe().iloc[-1]
            delta_bank = bank.balance - bank_before
            expected = row["Income"] - row["Spending"] - row["Housing"] - row["Taxes"]
            self.assertAlmostEqual(delta_bank, expected, delta=1.0)


class TestConstructionOrderIndependence(unittest.TestCase):
    """Acceptance: shuffling construction order yields identical DataCollector frames."""

    @staticmethod
    def _build_and_run(bank_first: bool):
        model = LifeModel(start_year=2020, end_year=2025, seed=42)
        family = Family(model)
        person = Person(family, "Lee", age=40, retirement_age=70, spending=Spending(model, base_annual=15000))
        if bank_first:
            BankAccount(person, company="Bank", balance=200000, interest_pct=0)
            Job(person, company="Co", role="Dev", salary=Salary(model=model, base_annual=90000))
        else:
            Job(person, company="Co", role="Dev", salary=Salary(model=model, base_annual=90000))
            BankAccount(person, company="Bank", balance=200000, interest_pct=0)
        model.run()
        return model.datacollector.get_model_vars_dataframe()

    def test_frames_identical_regardless_of_order(self):
        df1 = self._build_and_run(bank_first=True)
        df2 = self._build_and_run(bank_first=False)
        self.assertTrue(df1.equals(df2))


if __name__ == "__main__":
    unittest.main()
