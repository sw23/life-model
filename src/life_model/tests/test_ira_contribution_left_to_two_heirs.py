# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The nondeductible contribution of the year of a death, when the IRAs go to two people. All the IRAs are one contract with one
Form 8606 (IRC §408(d)(2)), so it is divided by the value of what each gets, as the rest of the basis is, whichever IRA it was
put in."""

import unittest

from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import RothConversionPolicy
from .test_inherited_ira_basis import _Case

#: The top of the 24% bracket of 2026 on a joint return (the packaged ``tax_years`` table).
TOP = 403_550


class TestAContributionOfTheYear(_Case):
    def two_iras(self, alex, first, second):
        """Alex's IRAs of 67,500 (7,500 of it put in this year) for ``first`` and of 22,500 for ``second``."""
        for heir, balance, contributed in ((first, 60_000, 7_500), (second, 22_500, 0)):
            ira = TraditionalIRA(alex, balance=balance, growth_pct=0)
            ira.contribute(contributed)
            ira.beneficiary = heir

    def test_each_heir_has_their_part_of_it(self):
        # Too much income, with a workplace plan, for a deduction. 7,500 x 67,500 / 90,000 = 5,625 and 7,500 x 22,500 / 90,000.
        self.start()
        alex = self.person("Alex", 800_000, age=45, covered=True)
        self.two_iras(alex, self.person("Bo"), self.person("Cy"))
        self.at(3, alex.die)
        self.finish()
        # (Bo has the 2,000 of after-tax money in Alex's workplace plan too.)
        basis = sorted((account.person.name, round(account.basis, 2)) for account in self.inherited())
        self.assertEqual(basis, [("Bo", 2_000), ("Bo", 5_625), ("Cy", 1_875)])

    def test_a_conversion_of_the_spouse_counts_theirs(self):
        self.start()
        alex = self.person("Alex", 60_000, age=45, covered=True, cash=900_000)
        bo = self.person("Bo", 60_000, age=62, covered=True, cash=900_000)
        alex.get_married(bo)
        self.two_iras(alex, self.person("Cy"), bo)
        TraditionalIRA(bo, balance=400_000, growth_pct=0)
        self.at(3, alex.die)
        bo.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=24)
        self.finish()
        (filed,) = [r for r in self.model.tax_returns.for_year(2026) if "Bo" in r.member_names]
        self.assertFalse(filed.adjustments.get("ira_deduction"))
        self.assertAlmostEqual(filed.taxable_ordinary_income, TOP, delta=1)
        self.assertEqual([round(a.basis, 2) for a in self.inherited()], [5_625])


if __name__ == "__main__":
    unittest.main()
