# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The net income of IRA contributions returned in more than one part, on the published 2026 year of the packaged
``tax_years`` table.

* "If more than one contribution was made as a regular contribution and is being returned from the IRA, the computation
  period begins immediately prior to the time the first contribution being returned was contributed" (Treas. Reg.
  §1.408-11(b)(3)): what is returned for the year has one net income, however the amount was found.
* A contribution converted in parts has grown in the traditional IRA until each conversion and in the Roth IRA since. The
  regulation has no rule for it: each part has its own growth.

2026: 7,500; a single person's Roth contribution is phased out from 153,000 to 168,000. An IRA here grows by the same factor
each month, so 21% a year is 10% in six months."""

import unittest

from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from .test_ira_excess_returned import _Case


class TestSeveralContributionsReturned(_Case):
    def test_one_net_income_for_what_the_income_limit_returns(self):
        # 3,750 in January and in July are worth 4,537.50 and 4,125 in December: 1,162.50 on 7,500, or 15.5%. 4,060 comes
        # back with 629.30: the MAGI is then 161,129.30, which allows (168,000 - 161,129.30) / 2 = 3,435.35, rounded up to
        # 3,440.
        self.start(160_500)
        roth = self.ira(RothIRA, 3_750, growth_pct=21)
        self.months(6)
        roth.contribute(3_750)
        self.model.step_year()
        principal, income = self.returned()
        self.assertAlmostEqual(principal, 4_060)
        self.assertAlmostEqual(income, 629.30)
        self.assertAlmostEqual(self.filed.agi, 161_129.30)
        self.assertAlmostEqual(roth.balance, 8_662.50 - 4_689.30)

    def test_the_last_contribution_alone(self):
        # 1,500 is over 6,000 of pay, all of it July's: 10%.
        self.start(6_000)
        roth = self.ira(RothIRA, 3_750, growth_pct=21)
        self.months(6)
        roth.contribute(3_750)
        self.model.step_year()
        self.assertAlmostEqual(self.returned()[0], 1_500)
        self.assertAlmostEqual(self.returned()[1], 150)


class TestAContributionConvertedInParts(_Case):
    def converted(self, roths_growth):
        self.start(1_000)
        traditional = self.ira(TraditionalIRA, 7_500, growth_pct=21)
        roth = self.ira(RothIRA, growth_pct=roths_growth)
        self.months(6)
        convert_to_roth(self.alex, 4_125, source=traditional, target=roth)
        self.months(3)
        convert_to_roth(self.alex, traditional.balance, source=traditional, target=roth)
        self.model.step_year()
        self.assertEqual(check_model(self.model), [])
        self.assertAlmostEqual(self.returned()[0], 6_500)
        return roth

    def test_all_of_its_growth_comes_out(self):
        roth = self.converted(21)
        self.assertAlmostEqual(self.returned()[1], 6_500 * 0.21)
        self.assertAlmostEqual(roth.balance, 1_210)

    def test_each_part_has_its_own(self):
        # The first 3,750 grew by 10% until July, the other by 15.4% (21% for nine months) until October; neither since. All
        # of the second comes out, and 2,750 of the first.
        self.converted(0)
        self.assertAlmostEqual(self.returned()[1], 3_750 * (1.21**0.75 - 1) + 2_750 * 0.1)


if __name__ == "__main__":
    unittest.main()
