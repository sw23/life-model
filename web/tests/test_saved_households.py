# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household that a visitor saved with an earlier version of the page still opens (``web/src/household/storage.ts``): the page
gives what it finds in the browser to the bridge's ``upgrade``, and the text of an opened file to ``parse``."""

import copy
import importlib.util
import json
import unittest
from pathlib import Path

import yaml

BRIDGE = Path(__file__).resolve().parents[1] / "src" / "engine" / "bridge.py"

EXPENSES = {"property_tax_pct": 1, "insurance_pct": 0.5}

#: Someone in Ontario, as the page saved them when format 2 still had these fields: when they last lived in a home of theirs on an
#: account, their returns, the years of homes sold and who is paid the child benefits in lists of the household by person, the
#: month a home was bought in another, the municipality in a block of the home, and two shares from 0 to 1.
SAVED = {
    "spec_version": 2,
    "meta": {"name": "Test", "start_year": 2026, "end_year": 2028, "default_country": "CA"},
    "people": [
        {
            "id": "pat",
            "name": "Pat",
            "age": 40,
            "birth": "1986-01",
            "retirement_age": 65,
            "residency": [{"country": "CA", "province": "ON"}],
            "spending": {"amount_annual": 30000, "growth_pct": "economy"},
            "jobs": [{"id": "job", "company": "Example Analytics", "salary_annual": 90000, "raise_pct": "economy"}],
            "accounts": [
                {"kind": "bank", "balance": 300000},
                {"kind": "tfsa", "country": "CA", "opening_room": 0, "canada": {"last_lived_in_own_home": 2024}},
            ],
            "housing": [
                {
                    "kind": "home",
                    "id": "house",
                    "purchase_price": 300000,
                    "purchase_year": 2025,
                    "mortgage": {"balance": 100000, "rate_pct": 4, "remaining_months": 240},
                    "expenses": EXPENSES,
                    "canada": {"municipality": "Toronto"},
                }
            ],
        }
    ],
    "canada": {
        "home_purchases": [{"home": "house", "month": "2025-11"}],
        "earlier_returns": [{"person": "pat", "year": 2025, "net_income": 88000}],
        "designated_years": [{"person": "pat", "years": [2022, 2023]}],
        "child_benefit_recipients": [{"person": "pat"}],
    },
    "events": [
        {
            "action": "buy_home",
            "person": "pat",
            "at": {"year": 2027, "month": 3},
            "home": {
                "kind": "home",
                "id": "condo",
                "purchase_price": 400000,
                "expenses": EXPENSES,
                "canada": {"municipality": "Toronto"},
            },
            "cash_funding": {
                "closing_costs": 5000,
                "cash_floor": 50000,
                "minimum_down_payment": 80000,
                "mortgage_limit": 320000,
                "rate_pct": 4,
                "term_years": 25,
                "down_payment_fraction": 0.6,
            },
        },
        {
            "action": "prepay_mortgage",
            "person": "pat",
            "home": "house",
            "at": {"year": 2027, "month": 6, "day": 30},
            "cash_fraction": 0.25,
        },
    ],
}


def upgraded() -> dict:
    """:data:`SAVED` with each field in its place."""
    found = copy.deepcopy(SAVED)
    (person,) = found["people"]
    del person["accounts"][1]["canada"], person["housing"][0]["canada"]
    person["housing"][0]["municipality"] = "Toronto"
    person["housing"][0]["purchase_year"] = "2025-11"
    person["tax_history"] = {
        "canada": {
            "returns": [{"year": 2025, "net_income": 88000}],
            "designated_years": [2022, 2023],
        }
    }
    person["last_lived_in_own_home"] = 2024
    del found["canada"]
    found["tax_elections"] = [{"election": "child_benefit_recipient", "person": "pat"}]
    purchase, prepayment = found["events"]
    purchase["home"] |= purchase["home"].pop("canada")
    del purchase["cash_funding"]["down_payment_fraction"], prepayment["cash_fraction"]
    purchase["cash_funding"]["cash_pct"], prepayment["cash_pct"] = 60, 25
    return found


class TestSavedHouseholds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("web_bridge_for_saves", BRIDGE)
        cls.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.bridge)

    def call(self, method, *args):
        reply = json.loads(self.bridge.call(method, json.dumps(args)))
        self.assertNotIn("error", reply)
        return reply["value"]

    def test_a_household_in_the_browser(self):
        found = self.call("upgrade", SAVED)
        self.assertEqual(found, upgraded())
        self.assertEqual(self.call("upgrade", found), found)

    def test_a_purchase_whose_block_was_on_the_event(self):
        # What format 2 had after the block of the home.
        saved = upgraded()
        purchase = saved["events"][0]
        purchase["canada"] = {"municipality": purchase["home"].pop("municipality"), "first_time_buyer": False}
        expected = upgraded()
        expected["events"][0]["first_time_buyer"] = False
        self.assertEqual(self.call("upgrade", saved), expected)

    def test_the_last_year_in_a_home_that_was_in_the_tax_history(self):
        # Where format 2 had it after the accounts and the household's list.
        saved = upgraded()
        (person,) = saved["people"]
        person["tax_history"]["canada"]["last_lived_in_own_home"] = person.pop("last_lived_in_own_home")
        self.assertEqual(self.call("upgrade", saved), upgraded())

    def test_it_can_be_simulated(self):
        outcome = self.call("run", self.call("upgrade", SAVED))
        self.assertEqual([one for one in outcome["findings"] if one["level"] == "error"], [])
        self.assertIsNotNone(outcome["nominal"])

    def test_a_file_that_the_page_saved(self):
        read = [self.call("parse", text) for text in (yaml.safe_dump(SAVED, sort_keys=False), json.dumps(SAVED))]
        expected = self.call("parse", json.dumps(upgraded()))
        self.assertEqual(expected["findings"], [])
        self.assertEqual(read, [expected, expected])


if __name__ == "__main__":
    unittest.main()
