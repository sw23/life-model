# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ``ira_basis`` invariant: what the year's Forms 8606 left untaxed is off the basis in the IRAs they are for (line 14 is
line 3 less line 13)."""

import unittest

from ..countries.us.agents.inherited import InheritedPretaxAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_traditional_iras
from ..invariants import check_model
from .test_inherited_ira_basis import _Case


class TestTheCheck(_Case):
    def household(self):
        self.start(2027)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=100_000, nondeductible_basis=50_000, growth_pct=0)
        self.own = TraditionalIRA(bo, balance=100_000, nondeductible_basis=10_000, growth_pct=0)
        self.at(1, alex.die)
        self.at(6, lambda: withdraw_from_traditional_iras(bo, 20_000), 2027)
        self.finish()

    def found(self):
        return [round(v.amount, 2) for v in check_model(self.model) if v.invariant == "ira_basis"]

    def test_basis_from_nowhere(self):
        self.household()
        self.own.nondeductible_basis += 100
        self.assertEqual(self.found(), [100])

    def test_basis_moved_to_another_form(self):
        self.household()
        (inherited,) = self.inherited()
        self.own.nondeductible_basis += 100
        inherited.basis -= 100
        self.assertEqual(sorted(self.found()), [-100, 100])

    def test_an_account_opened_in_the_run(self):
        self.start(2028)
        bo = self.person("Bo", age=62)
        self.at(6, lambda: TraditionalIRA(bo, balance=50_000, nondeductible_basis=20_000), 2027)
        self.at(9, lambda: withdraw_from_traditional_iras(bo, 10_000), 2027)
        self.finish()

    def test_basis_left_when_the_money_is_gone(self):
        # After a loss the last payment cannot return all of it; what is left ends with the account.
        self.start(2028)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=8_000, nondeductible_basis=8_000, growth_pct=-50)
        self.at(2, alex.die)
        self.at(6, lambda: InheritedPretaxAccount.withdraw_for(bo, 8_000))
        self.finish()
        self.assertEqual(self.agi("Bo"), 0)

    def test_a_run_that_nobody_survives(self):
        # Checked after the run: what 2026 noted of Alex's IRA is gone by the death in 2028.
        self.start(2030)
        alex, bo = self.person("Alex"), self.person("Bo", age=62)
        TraditionalIRA(alex, balance=40_000, nondeductible_basis=20_000, growth_pct=0)
        TraditionalIRA(bo, balance=10_000, nondeductible_basis=1_000, growth_pct=0)
        self.at(6, bo.die, 2026)
        self.at(6, lambda: withdraw_from_traditional_iras(alex, 10_000), 2026)
        self.at(3, alex.die, 2028)
        self.finish()

    def test_withdrawals_between_two_years(self):
        # Made after December's month and before January's: they are the new year's.
        self.start(2027)
        bo = self.person("Bo", age=62)
        TraditionalIRA(bo, balance=100_000, nondeductible_basis=50_000, growth_pct=0)
        withdraw_from_traditional_iras(bo, 10_000)
        self.model.step_year()
        withdraw_from_traditional_iras(bo, 10_000)
        self.model.step()
        self.assertEqual(self.found(), [])
        self.finish()
        self.assertAlmostEqual(self.agi("Bo", 2027), 5_000)


if __name__ == "__main__":
    unittest.main()
