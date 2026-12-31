# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Maryland's pension exclusion is for an "employee retirement system". The Comptroller's Technical Bulletin 51 (April 10, 2025),
II.F: "A traditional IRA, a Roth IRA, a rollover IRA, a simplified employee plan (SEP), a Keogh plan, ... does not qualify." A
Keogh plan is a qualified plan that a self-employed person sets up (IRS Pub. 560), as a solo 401(k) is.

Kim, 70, had a business until the end of 2025 and lives on the plan. What a former employer's 401(k) pays counts up to the
maximum of 2026, $40,600."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit


class TestMarylandsPensionExclusion(unittest.TestCase):
    def _run(self, *, solo, employers):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        kim = self.kim = Person(Family(self.model), "Kim", 70, 70, Spending(self.model, 60_000), state="MD")
        BankAccount(kim, company="Bank", balance=1_000, interest_pct=0)
        if employers:
            Job401kAccount(owner=kim, pretax_balance=employers, growth_pct=0)
        if solo:
            job = Job(
                kim,
                company="Kim's business",
                role="Owner",
                salary=Salary(self.model, base_annual=0, raise_pct=0),
                pay=BusinessProfit(),
            )
            Job401kAccount(job, pretax_balance=solo, growth_pct=1)
        self.model.run()
        (filed,) = self.model.tax_returns.values()
        # December sizes its draw with the exclusion that the return takes: nothing is short and little is left over.
        self.assertEqual(kim.debt, 0)
        self.assertLess(kim.bank_account_balance, 1)
        return filed

    def test_a_solo_401k_does_not_count(self):
        filed = self._run(solo=900_000, employers=0)
        self.assertGreater(filed.agi, 60_000)
        self.assertEqual(filed.state_return.subtractions, 0)

    def test_a_former_employers_401k_does(self):
        self.assertAlmostEqual(self._run(solo=0, employers=900_000).state_return.subtractions, 40_600, places=2)

    def test_with_both_only_the_employers_counts(self):
        """The employer's plan of 20,000, which grows least, pays first and is spent."""
        self.assertAlmostEqual(self._run(solo=900_000, employers=20_000).state_return.subtractions, 20_000, places=2)


if __name__ == "__main__":
    unittest.main()
