# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household that the page saved with fields under an earlier name still opens and runs (the bridge's ``upgrade`` and
``parse``)."""

import importlib.util
import json
import unittest
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / "src" / "engine" / "bridge.py"


def household(residence: dict, person: dict, **rest) -> dict:
    alex = {
        "id": "alex",
        "name": "Alex",
        "age": 60,
        "birth": "1966-01",
        "retirement_age": 60,
        "residency": [residence],
        "spending": {"amount_annual": 30000, "growth_pct": "economy"},
        "accounts": [{"kind": "bank", "balance": 300000}],
        **person,
    }
    meta = {"name": "Test", "start_year": 2026, "end_year": 2028, "default_country": residence.get("country", "US")}
    return {"spec_version": 2, "meta": meta, "people": [alex], **rest}


#: What was saved, and what it opens as.
SAVED = {
    "the health insurance of the form": (
        household(
            {"state": "NY"},
            {
                "insurance": [
                    {"kind": "health", "premium_annual": 6000, "coverage_amount": 1000000, "coverage_end_age": 64}
                ]
            },
        ),
        household({"state": "NY"}, {"insurance": [{"kind": "health", "premium_annual": 6000, "coverage_end_age": 64}]}),
    ),
    "a long-term care policy": (
        household({"state": "NY"}, {"insurance": [{"kind": "ltc", "premium_annual": 3000, "coverage_amount": 60000}]}),
        household({"state": "NY"}, {"insurance": [{"kind": "ltc", "premium_annual": 3000, "benefit_annual": 60000}]}),
    ),
    "a pension split in Canada": (
        household(
            {"country": "CA", "province": "ON"},
            {},
            tax_elections=[{"election": "pension_split", "person": "alex", "share": 40}],
        ),
        household(
            {"country": "CA", "province": "ON"},
            {},
            tax_elections=[{"election": "pension_split", "person": "alex", "share_pct": 40}],
        ),
    ),
}


class TestSavedFormat2Fields(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("web_bridge_for_fields", BRIDGE)
        cls.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.bridge)

    def call(self, method, *args):
        reply = json.loads(self.bridge.call(method, json.dumps(args)))
        self.assertNotIn("error", reply)
        return reply["value"]

    def test_each_opens_and_runs(self):
        for name, (saved, now) in SAVED.items():
            with self.subTest(name):
                found = self.call("upgrade", saved)
                self.assertEqual(found, now)
                self.assertEqual(self.call("upgrade", found), found)
                opened = [self.call("parse", json.dumps(data)) for data in (saved, now)]
                self.assertEqual(opened[0], opened[1])
                outcome = self.call("run", found)
                self.assertEqual([one for one in outcome["findings"] if one["level"] == "error"], [])
                self.assertIsNotNone(outcome["nominal"])


if __name__ == "__main__":
    unittest.main()
