# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The age a return counts for its filers (IRC §63(f)(1), §151(d)(5)(C)(ii); Treas. Reg. §1.151-1(c)(2); IRS Pub. 501 and 596,
rule 11): attained the day before the birthday, and for somebody who died in the year the age at death.

The amounts are those of 2026: a standard deduction of $32,200 on a joint return and $16,100 on a single one, $1,650 more for
each spouse of 65 ($2,050 for a single filer), and $6,000 of senior deduction each.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.ages import age_at_year_end, attained_age, attained_period
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.tax.credits import ReturnFacts, earned_income_credit_line, savers_credit
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType

S, J = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY


class _Household(unittest.TestCase):
    def person(self, name, birth, day=None, family=None, start=2026):
        if family is None:
            self.model = LifeModel(start_year=start, end_year=start + 1)
            family = Family(self.model)
        person = Person(family, name, None, 60, Spending(self.model, 0), birth=birth, birth_day=day)
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        return person

    def widowed(self, birth, months, pension=0, wages=0):
        """Lee, 70, and Kim, born in ``birth``, who dies after ``months`` months of 2026."""
        lee = self.person("Lee", "1956-03")
        kim = self.person("Kim", birth, family=lee.family)
        lee.get_married(kim)
        for _ in range(months):
            self.model.step()
        lee.income.add(IncomeType.PENSION, pension)
        lee.income.add(IncomeType.WAGES, wages)
        kim.die()
        return lee, kim


class TestAges(_Household):
    def test_a_birth_on_january_1_is_a_year_older(self):
        for birth, day, attained in (
            ("1962-01", 1, 65),
            ("1962-01", 2, 64),
            ("1962-01", None, 64),
            ("1961-12", 31, 65),
        ):
            with self.subTest(birth=birth, day=day):
                person = self.person("Lee", birth, day)
                self.assertEqual(attained_age(person, 2026), attained)
                self.assertEqual(age_at_year_end(person, 2026), 2026 - person.birth_year)

    def test_a_death_stops_the_age(self):
        for months, age in ((4, 64), (5, 65)):  # to May, then to June, the month of the birthday
            _, kim = self.widowed("1961-06", months)
            self.assertEqual(attained_age(kim, 2026), age)
            self.assertEqual(age_at_year_end(kim, 2026), age)

    def test_the_month_an_age_is_attained(self):
        for birth, day, expected in (("1961-07", 1, (2026, 6)), ("1961-07", 2, (2026, 7)), ("1962-01", 1, (2026, 12))):
            self.assertEqual(attained_period(self.person("Lee", birth, day), 65), expected)


class TestDeductions(_Household):
    def deductions(self, *members, status):
        taxes = USFilingUnit(list(members), status).get_income_taxes_due()
        return taxes.deductions

    def test_a_spouse_who_died_before_65(self):
        # Kim, born in June 1961, dies in May: only Lee is 65 or over. 32,200 + 1,650 + 6,000. In June both are.
        for months, expected in ((4, 39_850), (5, 47_500)):
            with self.subTest(months=months):
                lee, kim = self.widowed("1961-06", months, pension=100_000)
                self.assertAlmostEqual(self.deductions(lee, kim, status=J), expected)

    def test_a_birthday_on_january_1(self):
        # 65 on December 31, 2026: 16,100 + 2,050 + 6,000.
        for day, expected in ((1, 24_150), (2, 16_100)):
            with self.subTest(day=day):
                lee = self.person("Lee", "1962-01", day)
                lee.income.add(IncomeType.PENSION, 60_000)
                self.assertAlmostEqual(self.deductions(lee, status=S), expected)


class TestCredits(_Household):
    def eitc(self, ages, birthday_ages):
        facts = ReturnFacts(2026, J, 9_000, 0, earned_income=[9_000, 0], ages=ages, birthday_ages=birthday_ages)
        return earned_income_credit_line(facts, self.model.config_for_year(2026)).refundable

    def test_the_earned_income_credit_goes_by_the_age_at_death(self):
        # Pub. 596, rule 11, example 1: the filer is over 65, the spouse died under 65.
        for months, allowed in ((4, True), (5, False)):
            with self.subTest(months=months):
                lee, kim = self.widowed("1961-06", months, wages=9_000)
                taxes = USFilingUnit([lee, kim], J).get_income_taxes_due()
                self.assertEqual(taxes.credits_refundable.get("earned_income_credit", 0) > 0, allowed)

    def test_25_is_reached_the_day_before_the_birthday_and_65_on_it(self):
        self.person("Lee", "1956-03")
        for attained, birthday, allowed in ((25, 24, True), (24, 24, False), (65, 64, True), (65, 65, False)):
            with self.subTest(attained=attained, birthday=birthday):
                self.assertEqual(self.eitc([attained, 70], [birthday, 70]) > 0, allowed)

    def test_the_savers_credit_at_18(self):
        # Form 8880: born before January 2, 2009 (2026).
        for day, expected in ((1, 500), (2, 0)):
            lee = self.person("Lee", "2009-01", day)
            facts = ReturnFacts(2026, S, 15_000, 1_000, ages=[attained_age(lee, 2026)], savers_contributions=[1_000])
            self.assertAlmostEqual(savers_credit(facts, self.model.config_for_year(2026)).nonrefundable, expected)


if __name__ == "__main__":
    unittest.main()
