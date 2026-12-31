# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A traditional IRA contribution that is deducted in full is no basis (Form 8606, line 1), so the year's distributions are
taxed by the form: Pub. 590-B, Worksheet 1-1, which counts all the year's contributions as basis, is for somebody whose income
limits the deduction.

Kim earns W, of which 5% goes to a 401(k), and Lee puts the most into an IRA of 20,000 with 5,000 of basis. The couple's
compensation, 0.95 W, is less than the limit: the rest comes back, and what stays is deducted, since the income is far below the
phase-out. Lee converts 15,000: the untaxed part is 15,000 x 5,000 / (20,000 + 0.95 W). For W = 2,000 that leaves 11,575.34 to
tax."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..countries.us.tax.household import _ira_contributions
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary


class TestADeductedContribution(unittest.TestCase):
    def _filed(self, wages):
        self.model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        family = Family(self.model)
        kim, self.lee = (Person(family, name, 66, 70, Spending(self.model, 0), state="TX") for name in ("Kim", "Lee"))
        for person in (kim, self.lee):
            BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        kim.get_married(self.lee)
        job = Job(kim, company="Co", role="Clerk", salary=Salary(self.model, base_annual=wages, raise_pct=0))
        Job401kAccount(job, pretax_balance=0, pretax_contrib_pct=5)
        ira = TraditionalIRA(self.lee, balance=20_000, nondeductible_basis=5_000, growth_pct=0)
        self.lee.add_contribution_plan(ContributionPlan(ira, amount_annual="max"))
        LifeEvents(self.model, [LifeEvent(2026, "conversion", lambda: convert_to_roth(self.lee, 15_000), month=6)])
        self.model.run()
        (filed,) = self.model.tax_returns.values()
        return filed

    def test_is_not_counted_as_basis(self):
        for wages in range(2_000, 9_000, 500):
            with self.subTest(wages=wages):
                taxed = 15_000 * (1 - 5_000 / (20_000 + 0.95 * wages))
                self.assertAlmostEqual(self._filed(wages).ira_distributions_taxable, taxed, places=2)
        self.assertAlmostEqual(15_000 * (1 - 5_000 / 21_900), 11_575.34, places=2)

    def test_returned_in_full_leaves_no_contribution(self):
        """What is left of the monthly amounts in binary is not a contribution."""
        from ..countries.us.ira_year import contributed_iras

        lees = []
        for monthly in (0.1, 716.66, 1_000 / 3):
            model = LifeModel(start_year=2026, end_year=2026)
            lee = Person(Family(model), "Lee", 66, 70, Spending(model, 0), state="TX")
            ira = TraditionalIRA(lee, balance=0, growth_pct=0)
            for _ in range(12):
                ira.contribute(monthly)
            ira.take_back_contribution(lee, 12 * monthly)
            lees.append((contributed_iras(lee, "traditional"), _ira_contributions(lee, "traditional")))
        self.assertEqual(lees, [([], 0)] * 3)


if __name__ == "__main__":
    unittest.main()
