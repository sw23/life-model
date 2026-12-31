# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A conversion to the top of a bracket in the year a spouse who had put money in an IRA dies. Its income takes the late
spouse's deduction away, and their contribution is then basis in the IRAs the survivor has (Pub. 590-B, "IRA with basis":
"you can treat it as your own"), some of which the conversion and the survivor's other distributions recover."""

import unittest

from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from .test_inherited_ira_basis import _Case

#: Tops of the ordinary brackets of 2026 on a joint return (the packaged ``tax_years`` table).
TOPS = {24: 403_550, 32: 512_450}


class TestTheLateSpousesContribution(_Case):
    def couple(self, *, contributed=7_500, basis=0, fill=24, growth_pct=0, balance=60_000):
        self.start()
        alex = self.person("Alex", 60_000, age=45, covered=True, cash=900_000)
        self.bo = self.person("Bo", 60_000, age=62, covered=True, cash=900_000)
        alex.get_married(self.bo)
        self.alexs = TraditionalIRA(alex, balance=balance, nondeductible_basis=basis, growth_pct=growth_pct)
        self.alexs.contribute(contributed)
        TraditionalIRA(self.bo, balance=1_000_000, growth_pct=growth_pct)
        self.at(3, alex.die)
        self.bo.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=fill)
        return alex

    def taxable(self) -> float:
        self.finish()
        (filed,) = self.model.tax_returns.for_year(2026)
        self.assertEqual(set(filed.member_names), {"Alex", "Bo"})
        self.assertFalse(filed.adjustments.get("ira_deduction"))
        return filed.taxable_ordinary_income

    def test_it_is_basis_in_the_survivor_s_iras(self):
        # Of all that comes out, 7,500 of the value of all the IRAs is not taxed.
        for fill, top in TOPS.items():
            with self.subTest(fill=fill):
                self.couple(fill=fill)
                self.assertAlmostEqual(self.taxable(), top, delta=1)

    def test_with_distributions_of_both(self):
        # Alex's form comes first: with the contribution as basis it recovers more, and leaves the rest to Bo's.
        for basis in (0, 30_000):
            for growth_pct in (0, 15):
                with self.subTest(basis=basis, growth_pct=growth_pct):
                    alex = self.couple(basis=basis, growth_pct=growth_pct)
                    self.at(2, lambda alex=alex: convert_to_roth(alex, 30_000))
                    self.at(6, lambda: withdraw_from_traditional_iras(self.bo, 50_000))
                    self.assertAlmostEqual(self.taxable(), TOPS[24], delta=1)


if __name__ == "__main__":
    unittest.main()
