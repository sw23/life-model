# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A year's distributions that take out everything recover the basis there was, and no more (Form 8606: line 13 is at most line
3), also when each of many is a fraction of a cent off its share."""

import unittest

from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.profile import us_profile
from .test_inherited_ira_basis import _Case


class TestAllTheBasis(_Case):
    """1,000,000 with 3,000 of basis earns some 150 while eleven payments of 10,000 are made, which moves the untaxed part of
    each by less than half a cent, too little to post. In December the rest comes out."""

    def test_the_owner(self):
        self.start()
        bo = self.person("Bo", age=62)
        ira = TraditionalIRA(bo, balance=1_000_000, nondeductible_basis=3_000, growth_pct=0.02)
        for month in range(1, 12):
            self.at(month, lambda: withdraw_from_traditional_iras(bo, 10_000))
        self.at(12, lambda: withdraw_from_traditional_iras(bo, 2_000_000))
        self.finish()
        _, year = us_profile(bo).last_ira_year
        self.assertAlmostEqual(year.recovered, 3_000)
        self.assertAlmostEqual(ira.nondeductible_basis, 0)

    def test_an_heir(self):
        self.start()
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=1_000_000, nondeductible_basis=3_000, growth_pct=0.02)
        self.at(1, alex.die)
        for month in range(2, 12):
            self.at(month, lambda: InheritedPretaxAccount.withdraw_for(bo, 10_000))
        self.at(12, lambda: InheritedPretaxAccount.withdraw_for(bo, 2_000_000))
        self.finish()
        _, year = us_profile(bo).last_ira_year
        (form,) = year.inherited.values()
        self.assertAlmostEqual(form.recovered, 3_000)


if __name__ == "__main__":
    unittest.main()
