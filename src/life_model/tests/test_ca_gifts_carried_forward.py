# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Canadian return claims the gifts that lower its tax, and the rest is claimed later.

Pamphlet P113, "Carrying forward tax credits": "You do not have to claim the eligible amount of gifts you made on your income tax
and benefit return for the current year. It may be more beneficial for you to carry them forward and claim them on your return
for any of the next 5 years."
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.gifts import claimed_gifts
from ..countries.ca.on428 import ontario_return
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return
from .test_ca_payroll import employee

LAW = CAConfigModel.load_defaults().for_year(2026).this_year


def taxes(facts: T1Facts) -> tuple:
    federal = federal_return(facts, SINGLE, LAW.federal)
    return federal.tax, ontario_return(facts, SINGLE, federal, LAW.federal.senior_age, LAW.ontario).tax


class TestTheClaim(unittest.TestCase):
    def claim(self, **facts) -> float:
        return claimed_gifts(T1Facts(age=50, **facts), SINGLE, LAW)

    def test_what_brings_the_tax_to_zero(self):
        """At 30,000 the federal tax is 14% x (30,000 - 16,452) = 1,896.72, and a gift g saves 28 + 29% x (g - 200): it is gone
        at 200 + 1,868.72 / 0.29 = 6,643.862. Ontario's 5.05% x (30,000 - 12,989) = 859.06 less 10.10 + 11.16% x 6,443.862 =
        729.23 is under the 300 that its reduction takes off."""
        self.assertAlmostEqual(self.claim(interest=30000, gifts=20000), 6643.862, places=3)
        self.assertEqual(taxes(T1Facts(age=50, interest=30000, gifts=self.claim(interest=30000, gifts=20000))), (0, 0))

    def test_ontarios_reduction(self):
        """At 16,400 there is no federal tax, and Ontario's reduction leaves none of its 5.05% x 3,411 = 172.26."""
        self.assertEqual(self.claim(interest=16400, gifts=5000), 0)

    def test_nothing_to_save(self):
        self.assertEqual(self.claim(interest=16000, gifts=10000), 0)
        self.assertEqual(self.claim(gifts=10000), 0)

    def test_all_of_it_when_it_all_saves_tax(self):
        self.assertEqual(self.claim(interest=100000, gifts=5000), 5000)

    def test_no_more_than_the_income_limit(self):
        # 75% of 100,000, all of which saves tax? 14% x 58,523 and up is about 16,700, which 57,000 of gifts take off.
        whole = self.claim(interest=100000, gifts=90000)
        self.assertLess(whole, 75000)
        self.assertEqual(taxes(T1Facts(age=50, interest=100000, gifts=whole))[0], 0)
        self.assertEqual(
            taxes(T1Facts(age=50, interest=100000, gifts=whole)), taxes(T1Facts(age=50, interest=100000, gifts=90000))
        )


class TestTheYears(unittest.TestCase):
    def test_the_rest_is_claimed_in_the_next_years(self):
        """Pat has 30,000 of interest a year and gives 20,000 once, in 2026."""
        bank = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 1000000, "interest_pct": 3}
        gift = {"kind": "donation", "id": "gift", "charity": "Community Fund", "amount_annual": 20000, "end_year": 2026}
        spec = employee(jobs=[], accounts=[bank], giving=[gift])
        spec["meta"]["end_year"] = 2029
        spec["meta"]["accepted_warnings"] += ["fixed_growth"]
        spec["economy"] = {"inflation_pct": 0}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        profile = model.household.people["pat"].profile("CA")
        left = [sum(amount for _, amount in profile.carried_into(year).gifts) for year in range(2027, 2031)]
        self.assertGreater(left[0], 12000)
        self.assertEqual(left, sorted(left, reverse=True))
        claimed = [20000 - left[0], left[0] - left[1], left[1] - left[2]]
        for year, amount in zip((2026, 2027, 2028), claimed, strict=True):
            with self.subTest(year=year):
                self.assertGreater(amount, 5000)
                self.assertEqual(profile.returns[year].detail.federal.tax, 0)


if __name__ == "__main__":
    unittest.main()
