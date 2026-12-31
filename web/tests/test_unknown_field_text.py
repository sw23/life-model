# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the page says of a household with a field its simulator does not know, and of one that gives a 401(k)'s savings twice
(needs Node 22.18 or later)."""

import json
import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).parent))
from test_bridge import load_bridge
from test_finding_texts import page_texts

BANK = {"kind": "bank", "balance": 1000}


def household(*accounts: dict, **person) -> dict:
    jobs = [{"id": "job", "company": "Employer", "salary_annual": 70000, "raise_pct": "economy"}]
    alex = {"id": "alex", "name": "Alex", "age": 40, "birth": "1986-01", "retirement_age": 65, "jobs": jobs}
    alex |= {"spending": {"amount_annual": 30000}, "residency": [{"state": "NY"}], "accounts": [BANK, *accounts]}
    return {
        "spec_version": 2,
        "meta": {"name": "Test", "start_year": 2026, "end_year": 2028},
        "people": [alex | person],
    }


class TestTexts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = load_bridge()

    def test_a_field_of_a_later_version(self):
        text = json.dumps(household({"kind": "bank", "id": "b", "balance": 1, "minimum_balance": 5}))
        opened = self.bridge.parse(text)
        self.assertIsNone(opened["household"])
        (found,) = page_texts(opened["findings"])
        self.assertIn("“people[0].accounts[1].minimum_balance”", found["message"])
        self.assertIn("reload the page", found["advice"])

    def test_savings_given_twice(self):
        account = {"kind": "401k", "id": "k", "job": "job", "roth_contrib_pct": 6}
        plan = {"account": "k", "pay_pct": 10, "source": "payroll", "bucket": "roth"}
        findings = self.bridge.validate(household(account, contribution_plans=[plan]))
        (finding,) = (one for one in findings if one["level"] == "error")
        (found,) = page_texts([finding])
        self.assertIn("“Roth savings”", found["message"])
        self.assertIn("“Roth savings” to 0", found["advice"])
        self.assertEqual(found["path"], "")


if __name__ == "__main__":
    unittest.main()
