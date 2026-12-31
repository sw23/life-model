# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The age a return counts for its filers (IRC §63(f)(1), §151(d)(5)(C)(ii); Treas. Reg. §1.151-1(c)(2); IRS Pub. 501 and 596,
rule 11): attained the day before the birthday, and for somebody who died in the year the age at death.

The amounts are those of 2026: a standard deduction of $32,200 on a joint return and $16,100 on a single one, $1,650 more for
each spouse of 65 ($2,050 for a single filer), and $6,000 of senior deduction each.

The states: for 2025, Arizona's Form 140 instructions (box 8), California's Form 540 Booklet (line 9), Virginia's Form 760
instructions (pp.9 and 11) and Michigan's MI-1040 instructions (Schedule 1 line 26, and Form 4884 line 6b) count an age from
the day before the birthday; Illinois (35 ILCS 5/204(d)), Indiana (IC 6-3-1-3.5(a)(4)(B)) and Missouri (RSMo 143.131.2)
follow the federal rule; New Jersey's NJ-1040 instructions count the birthday ("65 or older on the last day of the tax
year (born in 1960 or earlier)"). In none does somebody who died before the age have it.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.ages import age_at_year_end, attained_age, attained_period
from ..countries.us.config import LTCPremiumLimit
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.tax.credits import ReturnFacts, earned_income_credit_line, savers_credit
from ..countries.us.tax.deductions import deductible_insurance_premiums
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.state import StateHousehold, StateMember, state_income_tax_detail
from ..insurance.general_insurance import Insurance, InsuranceType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType

S, J = FilingStatus.SINGLE, FilingStatus.MARRIED_FILING_JOINTLY


class _Household(unittest.TestCase):
    def person(self, name, birth, day=None, family=None, start=2026, state=None):
        if family is None:
            self.model = LifeModel(start_year=start, end_year=start + 1)
            family = Family(self.model)
        person = Person(family, name, None, 60, Spending(self.model, 0), birth=birth, birth_day=day, state=state)
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        return person

    def widowed(self, birth, months, pension=0, wages=0, state=None):
        """Lee, 70, and Kim, born in ``birth``, who dies after ``months`` months of 2026."""
        lee = self.person("Lee", "1956-03", state=state)
        kim = self.person("Kim", birth, family=lee.family, state=state)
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


class TestLongTermCarePremiums(_Household):
    """IRC §213(d)(10)(A): the limit of "an individual with an attained age before the close of the taxable year"."""

    def deducted(self, birth, months, day=None):
        kim = self.person("Kim", birth, day)
        self.model.year_config.tax.federal.ltc_premium_limits = [
            LTCPremiumLimit(max_age=60, limit=1860), LTCPremiumLimit(max_age=70, limit=4960)
        ]  # fmt: skip
        Insurance(kim, InsuranceType.LONG_TERM_CARE, "Example Mutual", premium_annual=24_000, coverage_amount=100_000)
        for _ in range(months):
            self.model.step()
        if months < 12:
            kim.die()
        return deductible_insurance_premiums(kim)

    def test_a_death_before_the_birthday(self):
        # Born in June 1965: 60 until June 2026. "Not more than 60": $1,860 in 2026; more than 60: $4,960.
        for months, expected in ((4, 1_860), (6, 4_960)):
            with self.subTest(months=months):
                self.assertAlmostEqual(self.deducted("1965-06", months), expected)

    def test_the_premium_of_a_spouse_who_died(self):
        # The premium was for somebody of 60, on a joint return with a survivor of 70.
        lee = self.person("Lee", "1956-03")
        kim = self.person("Kim", "1965-06", family=lee.family)
        lee.get_married(kim)
        limits = self.model.year_config.tax.federal.ltc_premium_limits
        self.assertEqual([row.limit for row in limits if row.max_age in (60, 70)], [1_860, 4_960])
        Insurance(kim, InsuranceType.LONG_TERM_CARE, "Example Mutual", premium_annual=24_000, coverage_amount=100_000)
        for _ in range(4):
            self.model.step()
        kim.die()
        self.assertAlmostEqual(deductible_insurance_premiums(kim), 1_860)
        self.assertEqual(deductible_insurance_premiums(lee), 0)

    def test_the_rest_of_a_life(self):
        # The band goes by the birthday, for one on January 1 too.
        self.assertAlmostEqual(self.deducted("1965-06", 11), 4_960)
        self.assertAlmostEqual(self.deducted("1966-01", 11, day=1), 1_860)


class TestStates(_Household):
    def state(self, state, *members, year=2026, status=S, **income):
        """The state return of ``members`` (age, attained age, birth year), the first with the income by type name."""
        totals = {t: float(income.get(t.name, 0)) for t in IncomeType}
        retirement = totals[IncomeType.PENSION] + totals[IncomeType.PRETAX_DISTRIBUTION]
        built = tuple(
            StateMember(age, 0 if i else retirement, birth, {} if i else totals, attained_age=attained)
            for i, (age, attained, birth) in enumerate(members)
        )
        agi = sum(totals.values())
        config = self.model.config_for_year(year)
        return state_income_tax_detail(totals, status, state, agi, config, household=StateHousehold(agi, members=built))

    def setUp(self):
        self.person("Lee", "1956-03")

    def test_a_65th_birthday_on_january_1(self):
        # Born on January 1, 1961: a return for 2025.
        born = (64, 65, 1961)
        for state, amount in (("AZ", 2100), ("IL", 1000), ("IN", 1000), ("MO", 2000), ("VA", 800)):
            with self.subTest(state=state):
                found = self.state(state, born, year=2025, WAGES=60000)
                before = self.state(state, (64, 64, 1961), year=2025, WAGES=60000)
                self.assertAlmostEqual(found.deduction - before.deduction, amount)
        self.assertAlmostEqual(self.state("CA", born, year=2025, WAGES=60000).credits, 2 * 153)
        self.assertAlmostEqual(self.state("VA", born, year=2025, WAGES=40000).subtractions, 12000)
        for state in ("GA", "MA", "MD", "NJ"):
            with self.subTest(state=state):
                counted = self.state(state, born, year=2025, PENSION=90000)
                self.assertEqual(counted, self.state(state, (64, 64, 1961), year=2025, PENSION=90000))

    def test_michigan_at_67(self):
        # "You are considered to turn 67 the day before your 67th birthday": born on January 1, 1959, 2025.
        self.assertAlmostEqual(self.state("MI", (66, 67, 1959), year=2025, WAGES=60000).subtractions, 20000 - 5800)
        self.assertAlmostEqual(self.state("MI", (66, 66, 1959), year=2025, WAGES=60000).subtractions, 0)

    def test_michigans_older_spouse_who_died_before_67(self):
        # Form 4884, line 6b: the older spouse "was born before January 2, 1959 and died during the tax year before
        # reaching age 67". The younger one's age does not count.
        older, younger = (65, 65, 1959), (66, 66, 1959)
        self.assertAlmostEqual(self.state("MI", older, younger, year=2025, status=J, WAGES=60000).subtractions, 0)
        died, wife = (65, 65, 1958), (66, 67, 1959)
        for members in ((died, wife), (wife, died)):
            self.assertAlmostEqual(self.state("MI", *members, year=2025, status=J, WAGES=60000).subtractions, 0)

    def test_a_spouse_who_died_before_65(self):
        # Kim, born in June 1961, dies in May or in June of 2026; Lee is 70.
        for state, lines, amount in (
            ("AZ", "deduction", 2100), ("CA", "credits", 158), ("GA", "subtractions", 30000), ("IL", "deduction", 1000),
            ("IN", "deduction", 1000), ("MA", "deduction", 700), ("MD", "subtractions", 40600), ("MO", "deduction", 1650),
            ("NJ", "deduction", 1000), ("VA", "deduction", 800),
        ):  # fmt: skip
            with self.subTest(state=state):
                found = []
                for months in (4, 5):
                    lee, kim = self.widowed("1961-06", months, wages=60_000, state=state)
                    kim.income.add(IncomeType.PENSION, 80_000)
                    detail = USFilingUnit([lee, kim], J).get_income_taxes_due().state_detail
                    found.append(getattr(detail, lines))
                self.assertAlmostEqual(found[1] - found[0], amount)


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
