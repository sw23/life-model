# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Social Security's age dates read the day of birth where the law does: an age is attained the day before the
birthday (20 CFR 404.2(c)(4)), so a person born on the 1st reaches full retirement age, and age 70, in the month before
the birth month, and takes the full retirement age of the previous birth year when born on January 1st (SSA POMS
RS 00615.003). Delayed retirement credits count the whole months from full retirement age to the first month of
entitlement (42 U.S.C. 402(w); 20 CFR 404.313), up to age 70. Without a day of birth the general case applies."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.social_security import SocialSecurity
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def _claimant(birth, claim_age, *, birth_day=None, fra_from_birth_year=False):
    model = LifeModel(start_year=2026, end_year=2027)
    kwargs = {} if birth_day is None else {"birth_day": birth_day}
    person = Person(Family(model), "Sam", None, 70, Spending(model, 0), birth=birth, **kwargs)
    BankAccount(person, company="Bank", balance=0)
    return SocialSecurity(person, claim_age, pia_override_monthly=2000, fra_from_birth_year=fra_from_birth_year)


class TestFullRetirementAge(unittest.TestCase):
    def test_born_on_january_first_takes_the_previous_years_age(self):
        # Treated as born December 31, 1959: 66 and 10 months, attained in October 2026.
        ss = _claimant("1960-01", 67, birth_day=1, fra_from_birth_year=True)
        self.assertAlmostEqual(ss.normal_retirement_age, 66 + 10 / 12)
        self.assertEqual(ss._fra_period(), (2026, 10))

    def test_born_on_the_first_reaches_it_a_month_early(self):
        ss = _claimant("1960-05", 67, birth_day=1)
        self.assertEqual(ss._fra_period(), (2027, 4))

    def test_other_days_and_no_day_keep_the_birth_month(self):
        for day in (None, 2, 15):
            with self.subTest(day=day):
                ss = _claimant("1960-05", 67, birth_day=day)
                self.assertEqual(ss._fra_period(), (2027, 5))

    def test_early_reduction_for_january_first_counts_to_that_month(self):
        # Entitled from January 2022 (62 throughout it), full retirement age in October 2026: 57 months early.
        ss = _claimant("1960-01", 62, birth_day=1, fra_from_birth_year=True)
        self.assertEqual(ss.claim_period, (2022, 1))
        self.assertAlmostEqual(ss.claim_adjustment(), 1 - (36 * 5 / 9 + 21 * 5 / 12) / 100)


class TestDelayedCredits(unittest.TestCase):
    def test_credits_count_whole_months_of_entitlement(self):
        # Claim age 67.3 (FRA 67, March 1958 birth): benefits from July 2025, four months after March 2025.
        ss = _claimant("1958-03", 67.3)
        self.assertEqual(ss.claim_period, (2025, 7))
        self.assertAlmostEqual(ss.claim_adjustment(), 1 + 4 * 8 / 12 / 100)

    def test_whole_year_claims_are_unchanged(self):
        ss = _claimant("1958-03", 70)
        self.assertAlmostEqual(ss.claim_adjustment(), 1.24)

    def test_credits_stop_at_70_attained_the_day_before(self):
        # Born on the 1st: full retirement age (Feb 2025) and 70 (Feb 2028) are attained a month early; the credits stop
        # at 70: 36 months, though the claim at 70 starts in the birth month.
        ss = _claimant("1958-03", 70, birth_day=1)
        self.assertEqual(ss._fra_period(), (2025, 2))
        self.assertAlmostEqual(ss.claim_adjustment(), 1 + 36 * 8 / 12 / 100)


if __name__ == "__main__":
    unittest.main()
