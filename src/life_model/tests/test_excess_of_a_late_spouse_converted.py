# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An IRA contribution without compensation, whose contributor dies, whose spouse takes the IRA over, converts it to a Roth
IRA and dies in the same year too: it comes out of the inherited Roth IRA that has the money, to its owner, with its net
income (IRC §408(d)(4); Treas. Reg. §1.408-11)."""

import unittest

from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..countries.us.tax.returned_contributions import EXCESS_TRADITIONAL_OVER_COMPENSATION, RETURNED_INCOME
from .test_inherited_ira_basis import _Case


class TestTheMoneyIsWithTheHeir(_Case):
    def household(self, *, growth_pct=0, own=0):
        """Bo puts 1,250 in an IRA and dies in March, Alex converts it in May and dies in October: Cy has the Roth IRAs."""
        self.start()
        alex, bo = self.person("Alex", age=62), self.person("Bo")
        cy = self.person("Cy", 300_000, age=40)
        alex.get_married(bo)
        for person in (alex, bo):
            person.estate_beneficiary = cy
        ira = TraditionalIRA(bo, growth_pct=growth_pct)
        if own:
            TraditionalIRA(alex, balance=own, growth_pct=growth_pct)
        RothIRA(alex, growth_pct=growth_pct)
        self.at(1, lambda: ira.contribute(1_250))
        self.at(3, bo.die)
        self.at(5, lambda: convert_to_roth(alex, 1_000_000))
        self.at(10, alex.die)
        self.finish()

    def entries(self, cause) -> list:
        return [entry for entry in self.model.ledger.entries if entry.cause == cause]

    def test_it_comes_out_of_the_inherited_roth_ira(self):
        self.household()
        (returned,) = self.entries(EXCESS_TRADITIONAL_OVER_COMPENSATION)
        self.assertAlmostEqual(returned.amount, 1_250)
        self.assertIn("InheritedRothAccount", returned.from_account)
        # Neither contributed nor converted: no deduction and no income.
        (filed,) = [r for r in self.model.tax_returns.for_year(2026) if "Bo" in r.member_names]
        self.assertEqual(set(filed.member_names), {"Alex", "Bo"})
        self.assertAlmostEqual(filed.agi, 0)
        self.assertAlmostEqual(self.agi("Cy"), 300_000)
        self.assertAlmostEqual(sum(a.balance for a in self.model.registries.inherited_roth_accounts.get_all_items()), 0)

    def test_with_its_net_income(self):
        # Every account earns 12% a year, so the 1,250 has earned what 1,250 at 12% has: Cy's income. Alex's own 20,000 stay
        # converted, with what they earned by then: the only income of the couple.
        self.household(growth_pct=12, own=20_000)
        (net_income,) = self.entries(RETURNED_INCOME)
        self.assertAlmostEqual(net_income.amount, 1_250 * 0.12, delta=0.01)
        self.assertAlmostEqual(self.agi("Cy"), 300_000 + net_income.amount)
        self.assertAlmostEqual(self.agi("Bo"), 20_000 * 1.12 ** (4 / 12), delta=0.01)


if __name__ == "__main__":
    unittest.main()
