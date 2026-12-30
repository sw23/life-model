# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whose a couple's minimum tax credit is, once they no longer file jointly.

IRC §53(b)(1) gives the credit for the minimum tax "imposed" on the taxpayer in earlier years. A widow could not use the
credit from her husband's stock options, which the couple's joint returns had carried (Vichich v. Commissioner, 146 T.C. 163
(2016), after the cases on net operating losses). No rule divides the credit of a joint return: here it goes by each
spouse's own incentive stock option spread, the only item that makes one in the model.

The worked return: a couple over 65 with $300,000 of income in 2026 and a spread of $400,000. Taxable income 300,000 - 32,200
- 2 x 1,650 = 264,500, regular tax 35,932 + 24% x (264,500 - 211,400) = $48,676. AMTI 700,000, less the exemption of
$140,200 = 559,800: 26% of 244,500 and 28% above = $151,854. AMT = $103,178. Without the spread the tentative tax is 26% x
159,800 = $41,548, below the regular tax, so the whole AMT is credit.
"""

import unittest

from ..checks import assert_conservation
from ..countries.us.profile import SEPARATE_RETURNS, us_profile
from ..lifeevents import LifeEvent
from ..tax.income import IncomeType
from .test_costs_of_a_decedent import _Household

CREDIT = 103_178.0


class TestTheCreditOfAJointReturn(_Household):
    def carried(self, spreads, before=(0, 0), income=300_000):
        """What Kim and Lee carry to 2027 after a joint return for 2026, with ``before`` carried in."""
        people = self.household(end=2026)
        self.events = []
        people[1].income.add(IncomeType.ORDINARY, income)
        for person, spread, credit in zip(people, spreads, before, strict=True):
            person.income.add_memo("iso_spread", spread)
            us_profile(person).amt_credit_carryforward = credit
        [self.tax_return] = self.run_model().tax_returns.values()
        return [round(us_profile(person).amt_credit_carryforward, 2) for person in people]

    def test_the_spouse_whose_options_they_were_keeps_it(self):
        self.assertEqual(self.carried((400_000, 0)), [CREDIT, 0])
        self.assertAlmostEqual(self.tax_return.amt, CREDIT, places=2)
        self.assertEqual(self.carried((0, 400_000)), [0, CREDIT])

    def test_by_each_spouses_own_spread(self):
        self.assertEqual(self.carried((100_000, 300_000)), [CREDIT / 4, CREDIT * 3 / 4])

    def test_what_a_return_uses_comes_off_both(self):
        # The credit allowed is 48,676 - 41,548 = 7,128, a quarter of it Kim's.
        self.assertEqual(self.carried((0, 0), (20_000, 60_000)), [20_000 - 1_782, 60_000 - 5_346])

    def test_what_is_left_and_what_is_new(self):
        self.assertEqual(self.carried((0, 400_000), (20_000, 0)), [20_000, CREDIT])


class TestAfterADeath(_Household):
    def used(self, owner, dies):
        """The credit used each year from 2026 to 2029, of $30,000 carried in. Kim dies in July of ``dies``."""
        kim, lee = self.household(end=2029)
        self.events = [LifeEvent(dies, "death", kim.die, month=7)]
        us_profile({"kim": kim, "lee": lee}[owner]).amt_credit_carryforward = 30_000
        for year in range(2026, 2030):
            self.events.append(LifeEvent(year, "income", lee.income.add, IncomeType.ORDINARY, 200_000, month=1))
        returns = {r.year: r for r in self.run_model().tax_returns.values()}
        assert_conservation(self.model)
        self.left = us_profile(lee).amt_credit_carryforward
        return [returns[year].credits.get("minimum_tax_credit", 0) for year in sorted(returns)]

    def test_the_deceaseds_credit_ends_with_the_year(self):
        for dies, years in ((2026, 1), (2027, 2)):
            with self.subTest(dies=dies):
                used = self.used("kim", dies)
                self.assertTrue(all(amount > 0 for amount in used[:years]), used)
                self.assertEqual(used[years:], [0] * (4 - years))
                self.assertEqual(self.left, 0)

    def test_the_survivors_own_credit_goes_on(self):
        used = self.used("lee", 2026)
        self.assertGreater(used[1], 0)
        self.assertAlmostEqual(sum(used) + self.left, 30_000, places=2)


class TestSeparateReturnsAfterAJointOne(_Household):
    def test_each_spouse_takes_their_own(self):
        kim, lee = self.household(end=2027)
        self.events = [LifeEvent(2027, "income", kim.income.add, IncomeType.ORDINARY, 200_000, month=1)]
        lee.income.add_memo("iso_spread", 400_000)
        us_profile(kim).elect(SEPARATE_RETURNS, True, first_year=2027)
        returns = self.run_model().tax_returns
        self.assertEqual(us_profile(kim).amt_credit_carryforward, 0)
        self.assertGreater(us_profile(lee).amt_credit_carryforward, 50_000)
        self.assertNotIn("minimum_tax_credit", returns[(2027, kim.unique_id)].credits)


if __name__ == "__main__":
    unittest.main()
