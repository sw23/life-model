# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The minimum tax of a parent who deducts child care: Form T691 (5000-T691, 2025), Part 1, line 52 adds the child care
expenses of line 21400 to the amounts of which 50% (line 79) comes back into adjusted taxable income."""

import unittest

from ..countries.ca.config import CAConfigModel
from ..countries.ca.on428 import ontario_return
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return

LAW = CAConfigModel.load_defaults().for_year(2026).this_year


class TestTheMinimumAmount(unittest.TestCase):
    def test_half_of_the_child_care_comes_back(self):
        # 60,000 of pay, a gain of 500,000, 16,000 of child care and 565 of enhanced CPP: taxable 60,000 + 250,000 - 16,565 =
        # 293,435. Adjusted: 293,435 + 250,000 + 50% x 16,565 = 551,717.50, less 181,440 at 20.5% = 75,906.8875. The credit
        # amounts are 14,829 + 14,829 for the child (the basic amount at its minimum) + 2,796.75 + 978 + 1,501 = 34,933.75,
        # at 14% = 4,890.725, of which half counts: 73,461.525.
        facts = T1Facts(
            age=36,
            employment=60000,
            capital_gains=500000,
            child_care_expenses=16000,
            child_care_limit=16000,
            enhanced_cpp_deduction=565,
            cpp_credit_base=2796.75,
            ei_credit_base=978,
            eligible_dependant_income=0.0,
        )
        federal = federal_return(facts, SINGLE, LAW.federal)
        self.assertEqual(federal.lines["T1:21400"], 16000)
        self.assertAlmostEqual(federal.tax, 73461.525, places=6)
        # Ontario's is 24.63% of the excess over the regular tax, with the 56% surtax on it.
        ontario = ontario_return(facts, SINGLE, federal, LAW.federal.senior_age, LAW.ontario)
        excess = 73461.525 - federal.lines["T1:42900"]
        self.assertAlmostEqual(ontario.lines["ON428:additional_minimum_tax"], excess * 0.2463 * 1.56, places=6)

    def test_no_child_care(self):
        # As in test_ca_tax: (900,000 - 181,440) x 20.5% less half of 2,076.06.
        federal = federal_return(T1Facts(age=50, capital_gains=900000), SINGLE, LAW.federal)
        self.assertAlmostEqual(federal.tax, 146266.77, places=2)


if __name__ == "__main__":
    unittest.main()
