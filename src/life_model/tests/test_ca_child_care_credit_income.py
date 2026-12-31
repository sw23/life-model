# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The family income Ontario's child care credit (CARE, line 63050) goes by.

Schedule ON479-A (5006-TCA, 2025), lines 1 to 4: for the claimant and for the supporting person each, net income (line
23600) plus the child care deduction (line 21400) plus the social benefits repayment (line 23500), the OAS pension that
is paid back.
"""

import unittest

from ..countries.ca.config import CAConfigModel
from ..countries.ca.couple import couple_terms
from ..countries.ca.on428 import ontario_return
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return

LAW = CAConfigModel.load_defaults().for_year(2026).this_year


def figured(facts: T1Facts, terms=SINGLE):
    federal = federal_return(facts, terms, LAW.federal, LAW.pensions)
    return federal, ontario_return(facts, terms, federal, LAW.federal.senior_age, LAW.ontario)


class TestTheRepaymentCounts(unittest.TestCase):
    def test_the_claimants_own(self):
        # 106,000 of pay and 9,000 of OAS, less 8,000 of child care: 107,000. The repayment is 15% x (107,000 - 95,323)
        # = 1,751.55. The family's adjusted income is 105,248.45 + 8,000 + 1,751.55 = 115,000: 19%.
        facts = T1Facts(age=66, oas_pension=9000, employment=106000, child_care_expenses=8000, child_care_limit=8000)
        federal, ontario = figured(facts)
        self.assertAlmostEqual(federal.recovery_tax, 1751.55, places=2)
        self.assertAlmostEqual(ontario.child_care_credit, 1520.00, places=2)

    def test_the_supporting_persons(self):
        # The one with less income claims: 20,000 of pay. The other has 92,500 of pension and 9,000 of OAS, and repays
        # 15% x (101,500 - 95,323) = 926.55. 20,000 + 101,500 = 121,500 is over 121,200: 15%. The net incomes alone
        # would be 17%.
        lower = T1Facts(age=40, employment=20000, child_care_expenses=8000, child_care_limit=8000)
        other = T1Facts(age=66, oas_pension=9000, pension=92500)
        terms = couple_terms((lower, other), 0, 0.0, LAW).terms
        self.assertAlmostEqual(figured(other, terms[1])[0].recovery_tax, 926.55, places=2)
        self.assertAlmostEqual(figured(lower, terms[0])[1].child_care_credit, 1200.00, places=2)


if __name__ == "__main__":
    unittest.main()
