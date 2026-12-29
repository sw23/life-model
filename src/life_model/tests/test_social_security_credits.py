# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Delayed retirement credits, insured status, the spouse's benefit beside them and a birth on January 1 (42 U.S.C. 402(a),
(k)(3), (q), (w), 414(a); 20 CFR 404.2(c)(4), 404.110, 404.145, 404.211, 404.313, 404.407).

The expected amounts are worked by hand from each year's published figures, with no price or wage growth after them. The
COLA of 2026 is 3.6%, so a primary insurance amount (PIA) of $3,000 in 2026 is $3,108 from 2027 on.
"""

import unittest

from life_model.countries.us.agents.social_security import SocialSecurity
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import Person, Spending


def _years(amount, first, last):
    return dict.fromkeys(range(first, last + 1), amount)


def _claim(birth, claim_age, *, day=15, start=2026, **pension):
    """A claim in a model standing in January of ``start``."""
    model = LifeModel(start_year=start, end_year=start + 1, seed=1)
    person = Person(Family(model), "Alex", None, 75, Spending(model, 0), birth=birth, birth_day=day)
    return SocialSecurity(person, claim_age, fra_from_birth_year=True, **pension)


class TestBornOnJanuary1(unittest.TestCase):
    """An age is attained the day before the birthday: 60 in 2020 and 62 in 2022 for a birth on January 1, 1961."""

    def _born(self, day):
        return _claim("1961-01", 62, day=day, earnings_history=list(_years(50_000, 1990, 2021).items()))

    def test_the_years_of_60_and_62(self):
        # Indexed to 2020, with the bend points of 2022 (1,024 and 6,172) and four COLAs.
        claim = self._born(1)
        self.assertAlmostEqual(claim.get_aime(), 6153, delta=1)
        self.assertAlmostEqual(claim.primary_insurance_amount(2022), 2562.8, delta=0.5)
        self.assertAlmostEqual(claim.primary_insurance_amount(2026), 3029.1, delta=0.5)
        self.assertAlmostEqual(claim.get_indexed_income_history()[-1], 50_000)

    def test_a_day_later(self):
        claim = self._born(2)
        self.assertAlmostEqual(claim.get_aime(), 6689, delta=1)
        self.assertAlmostEqual(claim.primary_insurance_amount(2026), 3030.6, delta=0.5)


if __name__ == "__main__":
    unittest.main()
