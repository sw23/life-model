# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A down payment sized from bank cash (``cash_funding``) leaves the land transfer tax that the purchase pays: Toronto's too, and less a
first-time buyer's refund.

On 800,000 Ontario's tax is 275 + 1,950 + 2,250 + 8,000 = 12,475 (Land Transfer Tax Act, s.2(1)), and Toronto's the same. The refund is at
most 4,000 of the first and 4,475 of the second."""

import unittest

import yaml

from ..api import build
from ..model import EventKind
from .test_ca_payroll import employee


class TestACashFundedPurchase(unittest.TestCase):
    def test_the_down_payment(self):
        for block, tax in (
            ({"first_time_buyer": False}, 12475),
            ({"first_time_buyer": True}, 8475),
            ({"municipality": "Toronto", "first_time_buyer": False}, 24950),
            ({"municipality": "Toronto", "first_time_buyer": True}, 16475),
        ):
            with self.subTest(**block):
                spec = employee(jobs=[], spending={"amount_annual": 0, "growth_pct": 0})
                spec["people"][0]["accounts"][0]["balance"] = 250000
                expenses = {"property_tax_pct": 0, "insurance_pct": 0}
                flat = {"kind": "home", "id": "flat", "name": "Flat", "purchase_price": 800000, "value_growth_pct": 0}
                funding = {"closing_costs": 3000, "cash_floor": 0, "minimum_down_payment": 160000}
                funding |= {"mortgage_limit": 640000, "rate_pct": 5, "term_years": 25}
                event = {"action": "buy_home", "person": "pat", "at": {"year": 2026, "month": 3}}
                event["first_time_buyer"] = block["first_time_buyer"]
                flat |= {"municipality": block.get("municipality"), "expenses": expenses}
                spec["events"] = [{**event, "home": flat, "cash_funding": funding}]
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                for _ in range(3):
                    model.step()
                self.assertAlmostEqual(model.household.items["flat"].purchase.down_payment, 247000 - tax, places=2)
                self.assertEqual(model.event_log.of_kind(EventKind.SHORTFALL_DEBT), [])
                self.assertAlmostEqual(model.household.people["pat"].bank_accounts[0].balance, 0, places=2)


if __name__ == "__main__":
    unittest.main()
