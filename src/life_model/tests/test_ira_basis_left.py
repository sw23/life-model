# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The basis that a year's Forms 8606 leave (line 14) reaches the forms that come after them in the same year: those of a
surviving spouse who dies too, of an heir who has spent the money by the year end, and of an heir who dies without one
(Pub. 590-B, "IRA with basis"; Form 8606, lines 1 to 14)."""

import unittest

from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.policies import convert_to_roth
from ..model import LifeModel
from ..people.family import Family
from .test_inherited_ira_basis import _Case


class TestTheBasisLeft(_Case):
    def test_a_couple_who_die_in_one_year(self):
        # Alex, with 100,000 of wages by March, puts in 7,500 that is not deductible; Bo, with 150,000 by September, takes the
        # IRA over. Bo's form: 7,500 of basis over the 47,500 at Bo's death and the 10,000 converted.
        self.start()
        alex = self.person("Alex", 400_000, age=45, covered=True)
        bo, cy = self.person("Bo", 200_000, age=45, covered=True), self.person("Cy", age=20)
        alex.get_married(bo)
        bo.estate_beneficiary = cy
        TraditionalIRA(alex, growth_pct=0).contribute(7_500)
        bos = TraditionalIRA(bo, balance=50_000, growth_pct=0)
        RothIRA(bo, growth_pct=0)
        self.at(3, alex.die)
        self.at(6, lambda: convert_to_roth(bo, 10_000, source=bos))
        self.at(9, bo.die)
        self.finish()
        untaxed = 10_000 * 7_500 / 57_500
        self.assertAlmostEqual(self.agi("Bo"), 100_000 + 150_000 + 10_000 - untaxed)
        # With the after-tax money of the 401(k)s, 1% of the pay.
        self.assertAlmostEqual(sum(account.basis for account in self.inherited()), 7_500 - untaxed + 2_500)

    def test_an_heir_who_has_spent_the_money(self):
        # Alex converts 50,000, all basis, and puts in 7,500 that is deductible. Alex's form: 50,000 / 57,500 of the 50,000 is
        # untaxed, and 6,521.74 of basis is left in the 7,500, which Bo has drawn by the year end.
        self.start()
        alex, bo = self.person("Alex", 40_000), self.person("Bo", age=62)
        alex.estate_beneficiary = bo
        TraditionalIRA(alex, growth_pct=0)
        ira = TraditionalIRA(alex, balance=50_000, nondeductible_basis=50_000, growth_pct=0)
        RothIRA(alex, growth_pct=0)
        self.at(1, lambda: convert_to_roth(alex, 50_000, source=ira))
        self.at(2, lambda: ira.contribute(7_500))
        self.at(3, alex.die)
        self.at(4, lambda: InheritedPretaxAccount.withdraw_for(bo, 7_500))
        self.finish()
        untaxed = 50_000 * 50_000 / 57_500
        self.assertAlmostEqual(self.agi("Alex"), 10_000 - 7_500 + 50_000 - untaxed)
        self.assertAlmostEqual(self.agi("Bo"), 7_500 - (50_000 - untaxed))

    def test_an_heir_who_dies_with_nobody_to_inherit(self):
        # Alex's 7,500 are not deductible, so 50,000 of the 100,000 in the IRA is basis. With the 2,000 of after-tax money in
        # the 401(k), 52,000 of 102,000 is, and as much of the 20,000 Bo draws is not taxed.
        self.start()
        alex, bo = self.person("Alex", 1_200_000, covered=True), self.person("Bo", age=62)
        ira = TraditionalIRA(alex, balance=92_500, nondeductible_basis=42_500, growth_pct=0)
        ira.contribute(7_500)
        self.at(2, alex.die)
        self.at(3, lambda: InheritedPretaxAccount.withdraw_for(bo, 20_000))
        self.at(5, bo.die)
        self.finish()
        self.assertAlmostEqual(self.agi("Bo"), 20_000 * 50_000 / 102_000)

    def test_a_year_without_income_limits(self):
        # The parameters of 2023 have no phase-outs. 20,000 of basis, 11,000 out in July, and 108,900 at the year end:
        # 20,000 / 119,900 of the 11,000 is not taxed, and as much is off the basis.
        self.model = LifeModel(start_year=2023, end_year=2023, checks="strict")
        self.assertIsNone(self.model.year_config.tax.federal.ira_phaseouts)
        self.family, self.events = Family(self.model), []
        bo = self.person("Bo", age=62)
        ira = TraditionalIRA(bo, balance=100_000, nondeductible_basis=20_000, growth_pct=21)
        self.at(7, lambda: withdraw_from_traditional_iras(bo, 11_000), 2023)
        self.finish()
        untaxed = 11_000 * 20_000 / 119_900
        self.assertAlmostEqual(self.agi("Bo", 2023), 11_000 - untaxed)
        self.assertAlmostEqual(ira.nondeductible_basis, 20_000 - untaxed)


if __name__ == "__main__":
    unittest.main()
