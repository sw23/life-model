# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A 401(k)'s other pre-tax withdrawals count toward its required minimum distribution of the year, as a traditional
IRA's do: every amount the plan distributes in the year counts (Treas. Reg. §1.401(a)(9)-5). Roth money and in-plan
conversions do not, and each plan has its own minimum."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.person_rules import withdraw_from_pretax_401ks, withdraw_from_roth_401ks
from ..countries.us.policies import convert_to_roth
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


def _retiree(**plan):
    model = LifeModel(start_year=2026, end_year=2026, checks="strict")
    lee = Person(Family(model), "Lee", 77, 65, Spending(model, 0))
    BankAccount(lee, company="Bank", balance=50_000, interest_pct=0)
    terms = {"pretax_balance": 192_000, "roth_balance": 60_000, "roth_basis": 0, "growth_pct": 0, **plan}
    return model, lee, Job401kAccount(owner=lee, **terms)


def _rmds(model) -> float:
    return sum(e.amount for e in model.ledger.entries if e.kind == "rmd")


class TestWithdrawalsCount(unittest.TestCase):
    def setUp(self):
        self.model, self.lee, self.plan = _retiree()
        self.model.step()
        self.minimum = self.plan.rmd_for_year
        self.assertAlmostEqual(_rmds(self.model), self.minimum / 12, places=6)

    def distributed(self) -> float:
        return 192_000 - self.plan.pretax_balance

    def test_a_large_withdrawal_leaves_nothing_more_to_take(self):
        withdraw_from_pretax_401ks(self.lee, 30_000)
        self.model.run()
        self.assertAlmostEqual(_rmds(self.model), self.minimum / 12, places=6)
        self.assertAlmostEqual(self.distributed(), self.minimum / 12 + 30_000, places=6)
        self.assertEqual(check_model(self.model), [])

    def test_a_small_one_leaves_the_rest_of_the_minimum(self):
        withdraw_from_pretax_401ks(self.lee, 1_000)
        self.model.run()
        self.assertAlmostEqual(_rmds(self.model), self.minimum - 1_000, places=6)
        self.assertAlmostEqual(self.distributed(), self.minimum, places=6)

    def test_the_accounts_own_withdraw_counts_its_pretax_part(self):
        self.plan.withdraw(1_000)
        self.assertEqual(self.plan.minimum.other, 1_000)

    def test_roth_money_does_not_count(self):
        withdraw_from_roth_401ks(self.lee, 20_000)
        self.model.run()
        self.assertAlmostEqual(_rmds(self.model), self.minimum, places=6)

    def test_a_conversion_does_not_count(self):
        convert_to_roth(self.lee, 50_000, source=self.plan)
        self.assertEqual(self.plan.minimum.other, 0)
        self.assertAlmostEqual(_rmds(self.model), self.minimum, places=6)

    def test_a_new_year_starts_again(self):
        withdraw_from_pretax_401ks(self.lee, 30_000)
        self.plan.on_year_start()
        self.assertEqual((self.plan.minimum.other, self.plan.minimum.taken), (0, 0))


class TestEachPlanHasItsOwnMinimum(unittest.TestCase):
    def test_one_plans_withdrawal_does_not_cover_another(self):
        model, lee, first = _retiree()
        second = Job401kAccount(owner=lee, pretax_balance=100_000, growth_pct=0)
        model.step()
        minimum = second.rmd_for_year
        withdraw_from_pretax_401ks(lee, 30_000)  # from the first plan
        model.run()
        self.assertGreater(first.minimum.other, 0)
        self.assertAlmostEqual(100_000 - second.pretax_balance, minimum, places=6)


class TestBeforeTheStartAge(unittest.TestCase):
    def test_withdrawals_are_unaffected(self):
        model, lee, plan = _retiree()
        lee.birth_year = 2026 - 66
        model.step()
        withdraw_from_pretax_401ks(lee, 5_000)
        model.run()
        self.assertEqual((_rmds(model), 192_000 - plan.pretax_balance), (0, 5_000))


if __name__ == "__main__":
    unittest.main()
