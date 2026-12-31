# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A system that keeps an average-cost pool has the December sale that pays its tax sized on the pool
(``TaxSystem.prospective_gain``).

**Worksheet** (stub country ZY, 10% up to 10,000 ZYD and 30% above, settled in December). Lou has 40,000 ZYD of pension and an
empty bank, so 1,000 + 30% x 30,000 = 10,000 of tax, 30% more of each gain, and an account worth 40,000 with a pool cost of 20,000:
half of a sale is gain, so a sale of ``g`` raises the tax by 15% of ``g``. The pension is spent. ``g = 10,000 / 0.85`` = 11,764.71.
On the first of two lots, which cost nothing, all of it would be gain: 14,285.71, of which 2,142.86 is left over. On a first lot
that cost its whole value, none would be: 10,000, and 1,500 of tax is unpaid.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.pension import Pension
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax_system import TaxSystemDefaults
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.zy import ZYTaxSystem

FREE, DEAR = Lot(20_000, 0, "2020-01"), Lot(20_000, 20_000, "2021-01")


class TestZYsDecemberSale(unittest.TestCase):
    def lou(self, system: ZYTaxSystem, *lots: Lot, checks: str = "strict"):
        register_stub_countries(self, zy=system)
        model = LifeModel(start_year=2030, end_year=2030, seed=1, checks=checks, config=stub_fx_config())
        lou = Person(Family(model), "Lou", 70, 65, Spending(model, base_annual=40_000), country="ZY")
        BankAccount(lou, company="Bank", balance=0.0, interest_pct=0.0)
        Pension(lou, company="Fund", vesting_years=0, benefit_annual=40_000, jurisdiction="ZY")
        lots = [Lot(lot.value, lot.cost_basis, "2020-01") for lot in lots]
        BrokerageAccount(lou, company="Broker", lots=lots, growth_pct=0.0, dividend_yield_pct=0.0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        return model, lou

    def test_it_is_sized_on_the_pool(self):
        for lots in ((FREE, DEAR), (DEAR, FREE)):
            with self.subTest(first_lots_cost=lots[0].cost_basis):
                self.doCleanups()
                system = ZYTaxSystem(settles_next_year=False, average_cost=True)
                model, lou = self.lou(system, *lots)
                result, _ = system.settled[(2030, lou.unique_id)]
                self.assertAlmostEqual(result.detail.pool_gains, 11_764.71 / 2, places=2)
                self.assertAlmostEqual(lou.brokerage_balance, 40_000 - 11_764.71, delta=0.02)
                self.assertLess(lou.bank_account_balance, 0.02)
                self.assertEqual([one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])

    def test_a_system_that_taxes_the_engines_gain_is_asked_nothing_else(self):
        """With a departure tax ZY keeps a pool for it, and taxes the engine's gain on a sale: here all of it."""
        system = ZYTaxSystem(settles_next_year=False, departure_tax_pct=30.0)
        self.assertTrue(system.keeps_basis)
        _, lou = self.lou(system, FREE, DEAR)
        self.assertAlmostEqual(lou.brokerage_balance, 40_000 - 10_000 / 0.7, delta=0.02)
        self.assertLess(lou.bank_account_balance, 0.02)

    def test_the_default_is_the_engines_gain(self):
        self.assertIsNone(TaxSystemDefaults().prospective_gain(None, 100.0))


if __name__ == "__main__":
    unittest.main()
