# Copyright 2025 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..model import LifeModel
from ..mortality_table import monthly_hazard, mortality_table_for
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from ..tax.income import IncomeType
from .helpers import run_months


class TestPension(unittest.TestCase):
    def _person(self, age, retirement_age, start_year=2020, end_year=2020):
        model = LifeModel(start_year=start_year, end_year=end_year)
        return Person(
            family=Family(model), name="Pat", age=age, retirement_age=retirement_age, spending=Spending(model, 0)
        )

    def test_no_benefit_before_retirement(self):
        person = self._person(age=50, retirement_age=65)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=24000)
        self.assertFalse(pension.is_eligible())
        self.assertEqual(pension.get_annual_benefit(), 0.0)

    def test_benefit_paid_once_retired(self):
        person = self._person(age=66, retirement_age=65)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=24000)
        self.assertTrue(pension.is_eligible())
        self.assertEqual(pension.get_annual_benefit(), 24000)

    def test_explicit_start_age_overrides_retirement(self):
        person = self._person(age=62, retirement_age=60)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=24000, start_age=65)
        # Retired but not yet at the pension's start age.
        self.assertTrue(person.is_retired)
        self.assertFalse(pension.is_eligible())
        person.age = 65
        self.assertTrue(pension.is_eligible())

    def test_pension_registered_on_owner(self):
        person = self._person(age=66, retirement_age=65)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=24000)
        self.assertIn(pension, person.pensions)

    def test_benefit_lands_in_cash_and_ordinary_income_not_fica(self):
        model = LifeModel(start_year=2020, end_year=2020)
        person = Person(family=Family(model), name="Pat", age=66, retirement_age=65, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=30000)

        # Isolate the deposits (before the year's tax settlement): a year is twelve monthly payments.
        run_months(model, pension.pre_step)

        # The full benefit is deposited as cash.
        self.assertEqual(person.bank_account_balance, 30000)
        # It is ordinary taxable income but NOT FICA wages.
        entries = [e for e in person.income.entries if e.income_type == IncomeType.PENSION]
        self.assertEqual(len(entries), 12)
        self.assertEqual(sum(e.amount for e in entries), 30000)
        self.assertEqual({e.fica_wages for e in entries}, {0.0})
        # Pension fills only the ordinary column of the ledger, never FICA wages.
        self.assertEqual(person.income.ordinary_taxable, 30000)
        self.assertEqual(person.income.fica_wages, 0.0)

    def test_pension_income_stat_recorded(self):
        model = LifeModel(start_year=2020, end_year=2020)
        person = Person(family=Family(model), name="Pat", age=66, retirement_age=65, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=30000)
        model.step_year()
        df = model.datacollector.get_model_vars_dataframe()
        self.assertEqual(dict(zip(df["Year"], df["Pension Income"]))[2020], 30000)

    def test_cola_compounds(self):
        model = LifeModel(start_year=2020, end_year=2022)
        person = Person(family=Family(model), name="Pat", age=66, retirement_age=65, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=10000, cola_pct=2.0)
        model.run()
        df = model.datacollector.get_model_vars_dataframe()
        pension_by_year = dict(zip(df["Year"], df["Pension Income"]))
        # Year 1 level, then +2% compounding each subsequent year.
        self.assertAlmostEqual(pension_by_year[2020], 10000, places=2)
        self.assertAlmostEqual(pension_by_year[2021], 10200, places=2)
        self.assertAlmostEqual(pension_by_year[2022], 10404, places=2)

    def test_no_cola_before_eligibility(self):
        # A pension not yet in pay does not accrue COLA.
        model = LifeModel(start_year=2020, end_year=2021)
        person = Person(family=Family(model), name="Pat", age=64, retirement_age=65, spending=Spending(model, 0))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=10000, cola_pct=2.0)
        model.run()  # ages 64 (2020), 65 (2021) -> becomes eligible in the final year only
        # Benefit was level while not in pay; COLA only compounds once benefits have started.
        self.assertAlmostEqual(pension.benefit_amount, 10200, places=2)

    def test_accrual_formula_sets_benefit(self):
        """years_of_service x multiplier% x final_salary: 30 x 1.5% x $80k = $36k a year."""
        person = self._person(age=66, retirement_age=65)
        pension = Pension(
            person,
            company="MegaCorp",
            vesting_years=5,
            years_of_service=30,
            benefit_multiplier_pct=1.5,
            final_salary_annual=80000,
        )
        self.assertAlmostEqual(pension.get_annual_benefit(), 36000, places=6)

    def test_unvested_pension_pays_nothing(self):
        person = self._person(age=66, retirement_age=65)
        pension = Pension(person, company="MegaCorp", vesting_years=5, benefit_annual=24000, years_of_service=3)
        self.assertFalse(pension.is_vested)
        self.assertFalse(pension.is_eligible())
        self.assertEqual(pension.get_annual_benefit(), 0.0)

    def test_partial_accrual_arguments_rejected(self):
        person = self._person(age=66, retirement_age=65)
        with self.assertRaises(ValueError):
            Pension(person, company="MegaCorp", vesting_years=5, benefit_multiplier_pct=1.5)


class TestAPensionAlreadyPaying(unittest.TestCase):
    """Its reductions are those of the age its payments began at, not of the age at the start of the run."""

    def _factor(self, age, *, married=False, **plan):
        model = LifeModel(start_year=2027, end_year=2028)
        family = Family(model)
        ann, bob = (
            Person(family, name, years, 50, Spending(model, 0), birth=f"{2027 - years}-01")
            for name, years in (("Ann", age), ("Bob", age - 3))
        )
        BankAccount(ann, company="Bank", balance=0, interest_pct=0)
        if married:
            ann.get_married(bob)
        pension = Pension(ann, company="Plan", vesting_years=5, benefit_annual=24000, start_age=60, **plan)
        model.step()
        return pension.commencement_factor

    def test_the_early_reduction(self):
        for age in (60, 62, 70):
            with self.subTest(age=age):
                factor = self._factor(age, normal_retirement_age=65, early_reduction_pct_per_year=6)
                self.assertAlmostEqual(factor, 0.7, places=12)

    def test_an_actuarial_survivor_reduction(self):
        terms = {"married": True, "survivor_pct": 50, "survivor_reduction": "actuarial"}
        self.assertAlmostEqual(self._factor(70, **terms), self._factor(60, **terms), places=12)

    def test_a_pension_that_vests_late_starts_then(self):
        plan = {"normal_retirement_age": 65, "early_reduction_pct_per_year": 6, "years_of_service": 4}
        self.assertIsNone(self._factor(62, **plan))
        model = LifeModel(start_year=2027, end_year=2028)
        person = Person(Family(model), "Ann", 62, 50, Spending(model, 0), birth="1965-01")
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        pension = Pension(person, company="Plan", vesting_years=5, benefit_annual=24000, start_age=60, **plan)
        pension.years_of_service = 5
        model.step()
        self.assertAlmostEqual(pension.commencement_factor, 0.82, places=12)


class TestCostOfLivingAdjustmentIsValued(unittest.TestCase):
    """A benefit that rises is worth more than a level one: its increases are part of the accrued benefit a lump sum must
    be worth (IRC §417(e)(3), §411(a)(7)), and of the present values an actuarial reduction makes equal."""

    def _present_value(self, person, monthly, cola, *, rate, first=12, **joint):
        """The payments month by month, on the life table of the U.S. pack."""
        table = mortality_table_for("US")

        def survival(age, gender):
            alive, out = 1.0, []
            for month in range(12 * (120 - age)):
                out.append(alive)
                alive *= 1 - monthly_hazard(table.annual_probability(age + month // 12, gender))
            return out

        own = survival(person.age, person.gender)
        other = survival(joint["age"], joint["gender"]) if joint else [0.0] * len(own)
        value = 0.0
        for month in range(max(len(own), len(other))):
            mine = own[month] if month < len(own) else 0.0
            theirs = other[month] if month < len(other) else 0.0
            paid = mine + (1 - mine) * theirs * joint.get("share", 0.0)
            raises = (month - first) // 12 + 1 if month >= first else 0
            value += monthly * paid * (1 + cola / 100) ** raises / (1 + rate / 100) ** (month / 12)
        return value

    def _couple(self, start="2027-01"):
        model = LifeModel(start=start, end_year=2028)
        family = Family(model)
        ann, bob = (
            Person(family, name, 65, 60, Spending(model, 0), gender=gender, birth=f"{2027 - 65}-01")
            for name, gender in (("Ann", GenderAtBirth.FEMALE), ("Bob", GenderAtBirth.MALE))
        )
        BankAccount(ann, company="Bank", balance=0, interest_pct=0)
        ann.get_married(bob)
        return ann, bob

    def test_the_lump_sum(self):
        for start, first in (("2027-01", 12), ("2027-10", 3)):
            for cola in (0.0, 2.0):
                with self.subTest(start=start, cola=cola):
                    ann, _ = self._couple(start)
                    pension = Pension(
                        ann,
                        company="Plan",
                        vesting_years=5,
                        benefit_annual=24000,
                        start_age=65,
                        cola_pct=cola,
                        lump_sum=True,
                        lump_sum_rate_pct=4.0,
                    )
                    ann.model.step()
                    expected = self._present_value(ann, 2000, cola, rate=4.0, first=first)
                    self.assertAlmostEqual(pension.stat_pension_income / expected, 1, places=4)

    def test_a_survivor_election_does_not_cut_a_lump_sum(self):
        """The accrued benefit a lump sum must be worth is a single life annuity (IRC §417(e)(3), §411(a)(7)), and a
        joint annuity is its actuarial equivalent (§417(b)), not worth less."""
        for reduction in (None, 10, "actuarial"):
            with self.subTest(reduction=reduction):
                ann, _ = self._couple()
                pension = Pension(
                    ann,
                    company="Plan",
                    vesting_years=5,
                    benefit_annual=24000,
                    start_age=65,
                    survivor_pct=50,
                    survivor_reduction=reduction,
                    lump_sum=True,
                    lump_sum_rate_pct=4.0,
                )
                ann.model.step()
                expected = self._present_value(ann, 2000, 0.0, rate=4.0)
                self.assertAlmostEqual(pension.stat_pension_income / expected, 1, places=4)

    def test_an_early_lump_sum_keeps_the_early_reduction(self):
        ann, _ = self._couple()
        terms = {"start_age": 65, "normal_retirement_age": 67, "early_reduction_pct_per_year": 6}
        pension = Pension(
            ann, company="Plan", vesting_years=5, benefit_annual=24000, lump_sum=True, lump_sum_rate_pct=4.0, **terms
        )
        ann.model.step()
        expected = self._present_value(ann, 2000 * 0.88, 0.0, rate=4.0)
        self.assertAlmostEqual(pension.stat_pension_income / expected, 1, places=4)

    def test_the_survivor_reduction(self):
        for cola in (0.0, 2.0):
            with self.subTest(cola=cola):
                ann, bob = self._couple()
                pension = Pension(
                    ann,
                    company="Plan",
                    vesting_years=5,
                    benefit_annual=24000,
                    start_age=65,
                    cola_pct=cola,
                    survivor_pct=100,
                    survivor_reduction="actuarial",
                )
                rate = ann.model.base_config.insurance.pension.lump_sum_interest_rate
                both = {"age": 65, "gender": bob.gender, "share": 1.0}
                expected = self._present_value(ann, 1, cola, rate=rate) / self._present_value(
                    ann, 1, cola, rate=rate, **both
                )
                self.assertAlmostEqual(pension.survivor_factor(), expected, places=4)


if __name__ == "__main__":
    unittest.main()
