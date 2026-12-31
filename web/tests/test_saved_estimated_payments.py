# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household with last year's tax on its estimated tax payments, as a visitor saved it with an earlier version of the page or
of the simulator, opens with it in the payers' tax history."""

import copy
import importlib.util
import json
import unittest
from pathlib import Path

import yaml

BRIDGE = Path(__file__).resolve().parents[1] / "src" / "engine" / "bridge.py"


def person(pid: str, profit: int) -> dict:
    return {
        "id": pid,
        "name": pid.title(),
        "age": 46,
        "retirement_age": 66,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 30000},
        "jobs": [{"kind": "self_employed", "business": "Shop", "net_profit_annual": profit}],
        "accounts": [{"kind": "bank", "id": f"{pid}_bank", "balance": 50000}],
        "insurance": [{"kind": "health", "premium_annual": 6000, "coverage_amount": 1000000}],
    }


POLICY = {"policy": "safe_harbor", "prior_year_tax": 21000, "prior_year_agi": 120000}

#: A couple who both pay, with the figures of their joint return on both.
SAVED = {
    "spec_version": 2,
    "meta": {"name": "Test", "start_year": 2026, "end_year": 2028},
    "people": [person("alex", 90000), person("blair", 40000)],
    "relationships": {"marriages": [{"spouses": ["alex", "blair"]}]},
    "estimated_payments": [{"person": "alex", **POLICY}, {"person": "blair", **POLICY}],
}


def upgraded() -> dict:
    found = copy.deepcopy(SAVED)
    for one in found["people"]:
        one["tax_history"] = {"us": {"returns": [{"year": 2025, "tax": 21000, "agi": 120000}]}}
        del one["insurance"][0]["coverage_amount"]  # a health policy's limit set nothing, and the format dropped it
    found["estimated_payments"] = [{"person": pid, "policy": "safe_harbor"} for pid in ("alex", "blair")]
    return found


class TestSavedEstimatedPayments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("web_bridge_for_estimates", BRIDGE)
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

    def test_it_can_be_simulated(self):
        outcome = self.call("run", self.call("upgrade", SAVED))
        self.assertEqual([one for one in outcome["findings"] if one["level"] == "error"], [])
        self.assertNotIn("safe_harbor_without_return", [one["code"] for one in outcome["findings"]])
        self.assertIsNotNone(outcome["nominal"])

    def test_a_file(self):
        """Of the page, and of version 0.6.0, which had the payments on the person."""
        old = copy.deepcopy(SAVED) | {"spec_version": 1}
        for one, paid in zip(old["people"], old.pop("estimated_payments"), strict=True):
            one["estimated_payments"] = {key: value for key, value in paid.items() if key != "person"}
            one["state"] = one.pop("residency")[0]["state"]
            one["self_employment"] = {key: value for key, value in one.pop("jobs")[0].items() if key != "kind"}
        expected = self.call("parse", json.dumps(upgraded()))
        for name, data in {"the page": SAVED, "0.6.0": old}.items():
            for text in (yaml.safe_dump(data, sort_keys=False), json.dumps(data)):
                with self.subTest(name=name):
                    self.assertEqual(self.call("parse", text), expected)


if __name__ == "__main__":
    unittest.main()
