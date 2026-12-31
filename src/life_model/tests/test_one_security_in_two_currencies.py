# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An average-cost pool of one security held in accounts of two currencies: the values are added in one of them.

The cost of a part of a group of identical properties is its share of the cost of all of them (Income Tax Act, s.47(1)), and an amount
in another currency counts at its value in Canadian dollars (s.261(2)).
"""

import unittest

import yaml

from ..account.brokerage import BrokerageAccount, Lot
from ..api import build
from ..cross_border import PoolBasis
from ..people.family import Family
from ..tax_system import Disposition
from .test_ca_acb import fund, gain, pools, sell
from .test_ca_first_home import saver
from .test_ca_saved_accounts import saved
from .test_stub_country_mechanisms import _FullPacks, _model, _person


class TestInCanada(unittest.TestCase):
    """100,000 CAD and 100,000 USD (140,000 CAD) of one fund, each bought for 50,000 of its currency: 120,000 CAD for 240,000."""

    def setUp(self):
        spec = saver(
            fund("here", 100000, 50000, security="XYZ"),
            fund("there", 100000, 50000, security="XYZ", currency="USD"),
            end=2027,
        )
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.4}}}}
        self.model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        self.model.step()

    def cost(self, key: str) -> float:
        return pools(self.model).cost(self.model.household.items[key])

    def test_a_sale_uses_the_part_it_is_of_the_whole_value(self):
        """59,000 CAD sold cost 29,500: a gain of 29,500. Then 14,000 CAD (10,000 USD) sold cost 7,000."""
        sell(self.model, "here", 59000)
        self.assertAlmostEqual(gain(self.model), 29500, places=6)
        sold = self.model.household.items["there"].withdraw(10000)
        self.model.household.people["pat"].receive_cash(
            sold, kind="withdrawal", from_account=self.model.household.items["there"], cause="a sale"
        )
        self.assertAlmostEqual(gain(self.model), 29500 + 7000, places=6)
        self.assertAlmostEqual(self.cost("here") + self.cost("there"), 120000 - 29500 - 7000, places=6)

    def test_each_accounts_part_of_the_cost(self):
        self.assertAlmostEqual(self.cost("here"), 50000, places=6)
        self.assertAlmostEqual(self.cost("there"), 70000, places=6)
        sell(self.model, "here", 59000)  # 41,000 and 140,000 are left, at half
        for model in (self.model, build(saved(self.model), seed=1)):
            costs = [pools(model).cost(model.household.items[key]) for key in ("here", "there")]
            self.assertAlmostEqual(costs[0], 20500, places=6)
            self.assertAlmostEqual(costs[1], 70000, places=6)


class TestTheNeutralPool(_FullPacks):
    def test_the_values_are_added_in_the_accounts_currency(self):
        """10,000 ZYD that cost 5,000, and 10,000 ZZD, worth 20,000 ZYD, that cost 5,000 (10,000 ZYD): half is gain in either."""
        model = _model()
        lou = _person(Family(model), "Lou", 50)
        accounts = [
            BrokerageAccount(
                lou, company=currency, lots=[Lot(10_000, 5_000, "2030-01")], currency=currency, security="XYZ"
            )
            for currency in ("ZYD", "ZZD")
        ]
        self.assertAlmostEqual(model.fx.convert(1.0, "ZZD", "ZYD"), 2.0, places=9)
        pool = PoolBasis("ZYD", by_security=True)
        for account, value in zip(accounts, (10_000, 20_000), strict=True):
            self.assertAlmostEqual(pool.cost(account), value / 2, places=6)
            self.assertAlmostEqual(pool.prospective_gain(account, 1_000), value / 20, places=6)
            sale = Disposition("brokerage_account", 10_000, 5_000, account.currency, (2030, 1), holding=account)
            self.assertAlmostEqual(pool.gain(sale, lou).amount, value / 2, places=6)


if __name__ == "__main__":
    unittest.main()
