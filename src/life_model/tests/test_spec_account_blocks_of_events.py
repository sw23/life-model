# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A country's block on the account of an ``add_account`` event reaches the account the event opens, as one on an account of the
start does."""

import unittest

from ..countries import item_block
from .test_spec_country_hooks import ZedlandJob, build, register_fragments, spec_with


class TestTheBlockOfAnOpenedAccount(unittest.TestCase):
    def test_it_is_delivered(self):
        register_fragments(self, zz={"block_field": "zedland", "item_blocks": {"BrokerageAccount": ZedlandJob}})
        opened = {"kind": "brokerage", "id": "fund", "company": "Broker", "balance": 100, "growth_pct": 0}
        opened["zedland"] = {"union_member": True}
        event = {"action": "add_account", "person": "rae", "at": {"year": 2026, "month": 2}, "account": opened}
        model = build(spec_with(events=[event]))
        model.step()
        model.step()
        self.assertEqual(item_block(model.household.items["fund"], "ZZ"), ZedlandJob(union_member=True))


if __name__ == "__main__":
    unittest.main()
