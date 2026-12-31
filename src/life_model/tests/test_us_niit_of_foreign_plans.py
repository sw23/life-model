# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The yearly growth of a TFSA and an RRSP on a U.S. return is net investment income.

IRC §1411(c)(5) and 26 CFR §1.1411-8 leave out what comes from a "qualified plan or arrangement", which "means any plan or arrangement
described in section 401(a), 403(a), 403(b), 408, 408A, or 457(b)", with the income of one that is includible without a distribution
(§1.1411-8(b)(3)). A plan under another country's law is none of these: §401(a) and §408(a) are about a trust "created or organized in
the United States". Its growth, which the return has as the mark-to-market of the funds in it, is counted like that of a fund outside a
plan (§1.1411-10(c)(2)(ii))."""

import unittest

import yaml

from ..api import build
from ..countries.us.income_rules import net_investment_income
from ..tax.income import IncomeEntry, IncomeType
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, couple, us_returns


class TestTheGrowthOfAForeignPlan(unittest.TestCase):
    def test_a_tfsa_and_an_rrsp(self):
        """8% of CAD 120,000 and of 1,500,000 is 129,600, $92,571.43 at 1.40. With a salary of $214,285.71 the income is more than that above
        the threshold of 125,000 of a separate return: 3.8% of all of it."""
        spec = couple(BOTH, CANADIAN, spending=0)
        pat = spec["people"][0]
        pat["jobs"] = [
            {"id": "job", "company": "Example Employer", "role": "Clerk", "salary_annual": 300000, "raise_pct": 0}
        ]
        pat["accounts"] += [
            {"kind": "tfsa", "id": "tfsa", "country": "CA", "balance": 120000, "growth_pct": 8},
            {"kind": "rrsp", "id": "rrsp", "country": "CA", "balance": 1500000, "growth_pct": 8},
        ]
        model = build(yaml.safe_dump(spec), seed=1)
        one = us_returns(model, model.run())["pat", 2026]
        self.assertAlmostEqual(one.total_income, 214285.71 + 92571.43, places=1)
        self.assertAlmostEqual(one.niit, 3517.71, places=2)

    def test_a_year_of_losses(self):
        """A fall comes off the other investment income, as the deduction of §1296(a)(2) does (Form 8960 instructions, line 6: "deduct from NII
        any amounts deducted from income for regular income tax purposes under section 1296(a)(2)"), and leaves none below zero."""
        interest = IncomeEntry(IncomeType.INTEREST, 10000.0, source="bank_interest")
        for source in ("pfic_mark_to_market", "foreign_account_growth"):
            for fall, hand in ((4000.0, 6000), (12000.0, 0)):
                with self.subTest(source=source, fall=fall):
                    entry = IncomeEntry(IncomeType.ORDINARY, -fall, source=source)
                    self.assertEqual(net_investment_income([interest, entry]), hand)


if __name__ == "__main__":
    unittest.main()
