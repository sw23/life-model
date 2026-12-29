# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The required minimum distribution by the owner's birth year and the spouse's age.

The denominators are those of 26 CFR 1.401(a)(9)-9(c) and (d); the rule for a spouse more than ten years younger is
1.401(a)(9)-5(c)(2), and the ages the distributions start at are 1.401(a)(9)-2(b)(2).
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.accounts import required_min_distrib, required_rmd_for_year, rmd_start_age
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.joint_life_table import joint_life_expectancy
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending

BALANCE = 1_000_000.0


def _model(start_year=2026, end_year=2026) -> LifeModel:
    return LifeModel(start_year=start_year, end_year=end_year, seed=1, checks="strict")


def _person(family, name, age) -> Person:
    person = Person(family, name, age, 65, Spending(family.model, base_annual=0))
    BankAccount(person, company="Bank", balance=10_000, interest_pct=0)
    return person


def _couple(model, age, spouse_age):
    family = Family(model)
    owner, spouse = _person(family, "Lee", age), _person(family, "Kim", spouse_age)
    owner.get_married(spouse)
    return owner, spouse


class TestJointLifeTable(unittest.TestCase):
    def test_published_values(self):
        for ages, years in {(75, 60): 28.3, (73, 62): 27.2, (72, 0): 84.7, (80, 60): 27.8, (120, 109): 2.0}.items():
            self.assertEqual(joint_life_expectancy(*ages), years, ages)

    def test_a_spouse_ten_years_younger_has_the_uniform_period(self):
        for age in range(72, 121):
            self.assertEqual(required_min_distrib(age, 1.0), 1.0 / joint_life_expectancy(age, age - 10), age)

    def test_ages_past_the_table_read_its_last_row(self):
        self.assertEqual(joint_life_expectancy(125, 100), joint_life_expectancy(120, 100))
        self.assertEqual(joint_life_expectancy(125, 114), joint_life_expectancy(120, 110))


class TestJointTableInARun(unittest.TestCase):
    def assert_paid(self, account, expected):
        self.assertAlmostEqual(account.stat_required_min_distrib, expected, places=1)

    def test_a_much_younger_spouse_lengthens_the_period(self):
        model = _model()
        owner, _ = _couple(model, 75, 60)
        ira = TraditionalIRA(owner, balance=BALANCE, growth_pct=0)
        plan = Job401kAccount(owner=owner, pretax_balance=BALANCE, growth_pct=0)
        model.run()
        self.assert_paid(ira, 35_335.69)  # 1,000,000 / 28.3
        self.assert_paid(plan, 35_335.69)
        self.assertEqual(check_model(model), [])

    def test_a_spouse_ten_years_younger_or_less_does_not(self):
        for spouse_age in (65, 70, 80):
            model = _model()
            owner, _ = _couple(model, 75, spouse_age)
            ira = TraditionalIRA(owner, balance=BALANCE, growth_pct=0)
            model.run()
            self.assert_paid(ira, 40_650.41)  # 1,000,000 / 24.6

    def test_the_spouse_must_be_the_account_s_beneficiary(self):
        """Each account's own beneficiary decides; one who died before the owner leaves it to the spouse."""
        model = _model()
        owner, spouse = _couple(model, 75, 60)
        child = _person(owner.family, "Ann", 40)
        gone = _person(owner.family, "Bo", 80)
        gone.is_deceased = True
        iras = {}
        for name, heir in {"child": child, "spouse": spouse, "gone": gone}.items():
            iras[name] = TraditionalIRA(owner, balance=BALANCE, growth_pct=0)
            iras[name].beneficiary = heir
        model.run()
        self.assert_paid(iras["child"], 40_650.41)
        self.assert_paid(iras["spouse"], 35_335.69)
        self.assert_paid(iras["gone"], 35_335.69)

    def test_a_marriage_that_ends_counts_through_its_last_year(self):
        """1.401(a)(9)-5(c)(2)(iii): the table for the year follows the marriage on January 1."""
        model = _model(end_year=2027)
        owner, spouse = _couple(model, 75, 60)
        ira = TraditionalIRA(owner, balance=BALANCE, growth_pct=0)
        model.step()
        spouse.die()
        while model.year == 2026:
            model.step()
        balance = ira.balance
        self.assertAlmostEqual(balance, BALANCE - BALANCE / 28.3, places=1)
        model.run()
        self.assertAlmostEqual(ira.balance, balance - balance / 23.7, places=1)

    def test_the_function_takes_the_owner_s_spouse(self):
        owner, _ = _couple(_model(), 75, 60)
        self.assertAlmostEqual(required_rmd_for_year(owner, BALANCE), BALANCE / 28.3)


class TestStartAge(unittest.TestCase):
    def test_by_birth_year(self):
        for birth, year, age in (
            (1949, 2022, 72),
            (1950, 2022, 72),
            (1951, 2024, 73),
            (1959, 2032, 73),
            (1960, 2035, 75),
        ):
            self.assertEqual(rmd_start_age(birth, year=year), age, birth)

    def test_a_distribution_was_due_at_72_in_2022(self):
        model = _model(2022, 2022)
        ira = TraditionalIRA(_person(Family(model), "Lee", 72), balance=BALANCE, growth_pct=0)
        model.run()
        self.assertAlmostEqual(ira.stat_required_min_distrib, 36_496.35, places=1)  # 1,000,000 / 27.4

    def test_nothing_was_due_at_71_in_2022_or_72_in_2023(self):
        model = _model(2022, 2024)
        ira = TraditionalIRA(_person(Family(model), "Lee", 71), balance=BALANCE, growth_pct=0)
        while model.year < 2024:
            model.step()
        self.assertEqual(ira.balance, BALANCE)
        model.run()
        self.assertAlmostEqual(ira.balance, BALANCE - BALANCE / 26.5, places=1)


if __name__ == "__main__":
    unittest.main()
