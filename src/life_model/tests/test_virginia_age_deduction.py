# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The income that limits Virginia's age deduction.

2025 Form 760 instructions, "Age 65 and Older Deduction Worksheet" (pp. 10-11; Va. Code §58.1-322.03(5)): $12,000 for each
filer of 65 or older, less a dollar for every dollar of "AFAGI" over $50,000 ($75,000 married). AFAGI is the federal
adjusted gross income (line 2) less the taxable Social Security benefits (line 7). Interest from U.S. obligations, which
Virginia subtracts further down the return, stays in it.
"""

import unittest

from .test_state_income_base import member, state_return


class TestIncomeLimit(unittest.TestCase):
    def _deduction(self, *members, social_security: float, treasury: float = 0.0) -> float:
        """The subtractions of the return but for Social Security and Treasury interest."""
        return state_return("VA", *members).subtractions - social_security - treasury

    def test_a_couple_under_the_limit_without_their_benefits(self):
        # FAGI 103,660 less 33,660 of benefits: AFAGI 70,000, under 75,000, so 12,000 each.
        couple = member(70, PENSION=70_000, SS_BENEFIT=20_400), member(70, SS_BENEFIT=13_260)
        self.assertAlmostEqual(self._deduction(*couple, social_security=33_660), 24_000)
        # 70,000 - 24,000 - 17,500 - 2 x (930 + 800) = 25,040; 720 + 5.75% of what is over 17,000.
        self.assertAlmostEqual(state_return("VA", *couple).tax, 720 + 0.0575 * 8_040, places=2)

    def test_the_phase_out_reads_what_is_left(self):
        # Couple: AFAGI 80,000 is 5,000 over: 24,000 - 5,000. Single: 55,000 is 5,000 over: 12,000 - 5,000.
        couple = member(70, PENSION=80_000, SS_BENEFIT=20_400), member(70, SS_BENEFIT=13_260)
        self.assertAlmostEqual(self._deduction(*couple, social_security=33_660), 19_000)
        single = member(70, PENSION=55_000, SS_BENEFIT=20_000)
        self.assertAlmostEqual(self._deduction(single, social_security=20_000), 7_000)

    def test_treasury_interest_stays_in_the_limit(self):
        single = member(70, PENSION=45_000, TREASURY_INTEREST=10_000, SS_BENEFIT=20_000)
        self.assertAlmostEqual(self._deduction(single, social_security=20_000, treasury=10_000), 7_000)

    def test_without_benefits_the_limit_is_the_federal_income(self):
        self.assertAlmostEqual(self._deduction(member(70, PENSION=60_000), social_security=0), 2_000)
        self.assertAlmostEqual(self._deduction(member(70, PENSION=62_000), social_security=0), 0)


if __name__ == "__main__":
    unittest.main()
