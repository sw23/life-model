# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The December sale that pays the year's tax is sized on the gain the tax system will book: in Canada the average cost's, half
each for a couple's joint account, not the gain of the engine's first lots."""

import unittest

import yaml

from ..api import build
from ..model import EventKind
from .test_ca_acb import BANK, fund
from .test_ca_first_home import saver

#: 300,000 that cost 300,000 and 300,000 that cost 10,000: the average cost is 51.7%.
NEW = {"value": 300000, "cost_basis": 300000, "acquired_month": 1}
OLD = {"value": 300000, "cost_basis": 10000, "acquired_month": 1}


class TestTheDecemberSale(unittest.TestCase):
    def ran(self, *lots, joint: bool = False):
        spec = saver(fund("fund", 0, 0, joint=joint) | {"lots": list(lots)}, birth="1970-03")
        (pat,) = spec["people"]
        pat["accounts"][0] = {**BANK, "balance": 1000}
        pat["spending"]["amount_annual"] = 200000
        if joint:
            robin = {**pat, "id": "robin", "name": "Robin", "accounts": [{**BANK, "id": "savings", "balance": 0}]}
            spec["people"].append({**robin, "spending": {"amount_annual": 0, "growth_pct": 0}})
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        # Strict checks refuse cash left in the bank after a sale.
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        return model

    def test_it_raises_the_tax_and_no_more(self):
        first = (OLD | {"acquired_year": 2010}, NEW | {"acquired_year": 2020})
        last = (NEW | {"acquired_year": 2010}, OLD | {"acquired_year": 2020})
        for lots in (first, last):
            for joint in (False, True):
                with self.subTest(first_lot_cost=lots[0]["cost_basis"], joint=joint):
                    model = self.ran(*lots, joint=joint)
                    owed = [one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT]
                    self.assertEqual(owed, [])
                    self.assertLess(sum(bank.balance for bank in model.registries.bank_accounts.get_all_items()), 1)


if __name__ == "__main__":
    unittest.main()
