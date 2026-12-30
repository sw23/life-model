# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whose a couple's capital losses are, once they no longer file jointly.

26 CFR §1.1212-1(c)(1)(iv): after a joint return, the short-term and the long-term carryover are each divided "on the basis
of their individual net long-term and net short-term capital losses for the preceding taxable year which gave rise to such
capital loss carryovers". A loss carried to a year is a loss of that year (IRC §1212(b)(1)), so it stays its owner's however
many joint returns it passes. The deceased's can be used on their last return, and by nobody after it (Rev. Rul. 74-175).
"""

import unittest

from ..checks import assert_conservation
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..lifeevents import LifeEvent
from ..tax.income import IncomeType
from .test_costs_of_a_decedent import _Household

ST, LT = IncomeType.SHORT_TERM_CAPITAL_GAIN, IncomeType.LONG_TERM_CAPITAL_GAIN


class TestAfterAJointReturn(_Household):
    def carried(self, gains, before=(0, 0), *, allowance=3_000):
        """What Kim and Lee carry on after a joint return with ``gains``, (short, long) for each, and ``before`` carried
        in."""
        people = self.household()
        for person, (short, long), loss in zip(people, gains, before, strict=True):
            person.income.add(ST, short)
            person.income.add(LT, long)
            us_profile(person).capital_loss_carryforward = loss
        self.model.year_config.tax.federal.capital_loss_ordinary_offset = allowance
        USFilingUnit(people, FilingStatus.MARRIED_FILING_JOINTLY)._apply_capital_loss_netting()
        return [round(us_profile(person).capital_loss_carryforward, 6) for person in people]

    def test_the_regulations_example(self):
        # §1.1212-1(c)(2), Example 2: of 14,000, H has 4,000 long-term and 9,000 short-term, and W 1,000 short-term.
        self.assertEqual(self.carried([(-9_000, -7_000), (-1_000, 3_000)], allowance=0), [13_000, 1_000])

    def test_a_loss_carried_through_another_year_stays_its_owners(self):
        self.assertEqual(self.carried([(0, 0), (0, 0)], (0, 47_000)), [0, 44_000])
        self.assertEqual(self.carried([(0, 0), (0, 0)], (47_000, 0)), [44_000, 0])

    def test_both_carry_losses(self):
        # 3,000 of 63,000 is deducted: a twenty-first of each part.
        self.assertEqual(self.carried([(0, 0), (0, 0)], (42_000, 21_000)), [40_000, 20_000])

    def test_a_new_loss_beside_an_old_one(self):
        self.assertEqual(self.carried([(-21_000, 0), (0, 0)], (0, 42_000)), [20_000, 40_000])

    def test_a_gain_uses_its_owners_loss_first(self):
        # Kim's 30,000 of losses less their own gain of 10,000, beside Lee's 43,000: 63,000 less 3,000.
        self.assertEqual(self.carried([(10_000, 0), (0, 0)], (30_000, 43_000)), [19_047.619048, 40_952.380952])

    def test_the_allowance_comes_off_the_short_term_loss(self):
        # §1212(b)(2): Kim's long-term 20,000 is all carried, Lee's short-term 5,000 less 3,000.
        self.assertEqual(self.carried([(0, -20_000), (-5_000, 0)]), [20_000, 2_000])


class TestAfterADeath(_Household):
    def used(self, owner, dies):
        """The loss deducted each year from 2026 to 2029, after one of 50,000 in 2026. Kim dies in July of ``dies``."""
        kim, lee = self.household(end=2029)
        self.events = [LifeEvent(dies, "death", kim.die, month=7)]
        {"kim": kim, "lee": lee}[owner].income.add(LT, -50_000)
        for year in (2026, 2027, 2028, 2029):
            self.events.append(LifeEvent(year, "income", lee.income.add, IncomeType.ORDINARY, 120_000, month=1))
        returns = {r.year: r for r in self.run_model().tax_returns.values()}
        assert_conservation(self.model)
        self.left = us_profile(lee).capital_loss_carryforward
        return [round(120_000 - returns[year].agi) for year in sorted(returns)]

    def test_the_deceaseds_loss_ends_with_the_year(self):
        self.assertEqual(self.used("kim", 2026), [3_000, 0, 0, 0])
        self.assertEqual(self.used("kim", 2027), [3_000, 3_000, 0, 0])
        self.assertEqual(self.used("kim", 2028), [3_000, 3_000, 3_000, 0])
        self.assertEqual(self.left, 0)

    def test_the_survivors_own_loss_goes_on(self):
        for year in (2026, 2027, 2028):
            with self.subTest(year=year):
                self.assertEqual(self.used("lee", year), [3_000] * 4)
                self.assertAlmostEqual(self.left, 38_000)


class TestABusinessLossAfterADeath(_Household):
    def test_each_spouse_carries_their_own(self):
        for owner, expected in (("kim", 0), ("lee", 200_000)):
            with self.subTest(owner=owner):
                kim, lee = self.household(end=2028)
                self.events = [LifeEvent(2027, "death", kim.die, month=7)]
                us_profile({"kim": kim, "lee": lee}[owner]).net_operating_loss_carryforward = 200_000
                returns = {r.year: r for r in self.run_model().tax_returns.values()}
                self.assertEqual(sorted(returns), [2026, 2027, 2028])
                self.assertEqual(us_profile(lee).net_operating_loss_carryforward, expected)


if __name__ == "__main__":
    unittest.main()
