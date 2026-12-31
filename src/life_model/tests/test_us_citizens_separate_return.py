# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The separate U.S. return of a citizen whose spouse is a non-resident alien.

A couple may file jointly only when neither is a non-resident alien at any time in the year (IRC §6013(a)(1)), unless they elect to
(§6013(g)). The standard deduction of a married person filing separately is half of a joint return's (§63(c)(2)): $16,100 for 2026
(Rev. Proc. 2025-32)."""

import unittest

import yaml

from ..api import build
from .test_ca_us_citizen_december_sale import citizen, fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, couple, ran, us_returns


def citizens_return(spec: dict):
    model, result = ran(spec)
    return next(iter(us_returns(model, result).values()))


class TestTheStandardDeduction(unittest.TestCase):
    def test_a_citizen_with_a_canadian_spouse(self):
        """Whoever is first of the two. The fund has risen by CAD 350,000 for the citizen's half: USD 250,000."""
        for titled, other in ((BOTH, CANADIAN), (CANADIAN, BOTH)):
            with self.subTest(titled=titled):
                one = citizens_return(couple(titled, other, fund(800000, 100000, joint=True)))
                self.assertEqual(one.filing_status, "MARRIED_FILING_SEPARATELY")
                self.assertEqual(one.standard_deduction, 16100)
                self.assertAlmostEqual(one.taxable_income, 250000 - 16100, places=2)

    def test_two_citizens(self):
        one = citizens_return(couple(BOTH, BOTH, fund(800000, 100000, joint=True)))
        self.assertEqual((one.filing_status, one.standard_deduction), ("MARRIED_FILING_JOINTLY", 32200))

    def test_a_spouse_taken_as_a_resident(self):
        """The election of §6013(g) makes the return a joint one."""
        spec = couple(BOTH, CANADIAN, fund(800000, 100000, joint=True))
        spec["tax_elections"] = [{"election": "nonresident_spouse_as_resident", "person": "pat"}]
        one = citizens_return(spec)
        self.assertEqual((one.filing_status, one.standard_deduction), ("MARRIED_FILING_JOINTLY", 32200))

    def test_a_couple_of_citizens_who_file_separately(self):
        """Each has half of a joint return's."""
        spec = couple(BOTH, BOTH, fund(800000, 100000, joint=True))
        spec["tax_elections"] = [{"election": "married_filing_separately", "person": "pat"}]
        model, result = ran(spec)
        self.assertEqual([one.standard_deduction for one in us_returns(model, result).values()], [16100, 16100])

    def test_somebody_single(self):
        model = build(yaml.safe_dump(citizen(fund(300000, 100000))), seed=1, checks="strict")
        (one,) = [one for one in model.run().tax_returns.values() if hasattr(one, "standard_deduction")]
        self.assertEqual(one.standard_deduction, 16100)


if __name__ == "__main__":
    unittest.main()
