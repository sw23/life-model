# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``Home(purchase=)`` takes a :class:`HomePurchase` or None: anything else is an error that says so."""

import unittest

from ..account.bank import BankAccount
from ..housing.home import Home, HomeExpenses, HomePurchase
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .spec_helpers import fixture_config


class TestPurchaseArgument(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, config=fixture_config())
        self.person = Person(Family(self.model), "Alex", 40, 65, Spending(self.model, base_annual=0))
        self.expenses = HomeExpenses(self.model)
        self.bank = BankAccount(self.person, company="Bank", balance=100000, interest_pct=0)

    def _home(self, purchase) -> Home:
        return Home(self.person, "House", 50000, expenses=self.expenses, purchase=purchase)

    def test_a_flag_is_refused_before_anything_changes(self):
        agents = len(self.model.agents)
        for flag, instead in ((True, "purchase=HomePurchase(down_payment="), (False, "leave it out")):
            with self.subTest(purchase=flag):
                with self.assertRaisesRegex(TypeError, "HomePurchase") as caught:
                    self._home(flag)
                self.assertIn(instead, str(caught.exception))
                self.assertIn(repr(flag), str(caught.exception))
        self.assertEqual((len(self.model.agents), len(self.person.homes)), (agents, 0))

    def test_a_purchase_and_none_are_accepted(self):
        self._home(None)
        self.assertEqual(self.bank.balance, 100000)
        self._home(HomePurchase(down_payment=50000, closing_cost_pct=0))
        self.assertEqual(self.bank.balance, 50000)


if __name__ == "__main__":
    unittest.main()
