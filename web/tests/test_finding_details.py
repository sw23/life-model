# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the page says of a finding goes by its code and by the household, whatever the words of its message (needs Node 22.18
or later)."""

import copy
import sys
import unittest
from pathlib import Path

from life_model.spec import validate

sys.path.append(str(Path(__file__).parent))
from test_bridge import load_bridge
from test_finding_texts import page_texts, unfit_words
from test_form_edits import edited_households

PLAN = "Alex: add 401k"


def knows(code: str) -> bool:
    """Whether the simulator can warn with a code; False too for one that has no list of its codes."""
    return code in getattr(validate, "warning_codes", frozenset)()


class TestFindingDetails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = load_bridge()
        cls.edited = edited_households()

    def coded(self, code: str, path: str, household: dict) -> dict:
        finding = {"level": "warning", "path": path, "message": "Other words.", "fix": "Other advice.", "code": code}
        return self.bridge._coded(finding, household)

    def test_a_percentage_is_the_household_s(self):
        household = {"economy": {"inflation_pct": 0.5, "paths": {"wage_growth_pct": {"2027": 0.02, "2028": -0.04}}}}
        inflation = self.coded("fraction_percent", "economy.inflation_pct", household)
        self.assertEqual(inflation["details"], {"value": "0.5", "meant": "50"})
        by_year = self.coded("fraction_percent", "economy.paths.wage_growth_pct", household)
        self.assertEqual(by_year["details"], {"value": "-0.04", "meant": "-4"})
        for path in ("economy.cash_yield_pct", "people[3].x_pct", "", "economy.inflation_pct.x"):
            self.assertEqual(self.coded("fraction_percent", path, household)["details"], {}, path)

    def test_events_out_of_order_are_both_named(self):
        household = {
            "events": [
                {"action": "sell_home", "home": "condo"},
                {"action": "buy_home", "home": {"id": "condo"}, "name": "A condo"},
            ]
        }
        found = self.coded("event_order", "events[0].home", household)
        self.assertEqual(found["details"], {"event": "sell_home", "source": "A condo"})
        (text,) = page_texts([found])
        self.assertEqual(
            text["message"], "“Sell a home” comes before “A condo”, so what it is about does not exist yet."
        )
        plan = self.coded("event_order", "people[0].contribution_plans[0].account", {**household, "people": []})
        self.assertEqual(plan["details"], {})
        self.assertEqual(page_texts([plan])[0]["advice"], "Other advice.")

    def test_a_plan_names_its_owner_and_account(self):
        accounts = [{"kind": "bank"}, {"kind": "hsa", "id": "h"}]
        person = {"name": "Pat", "accounts": accounts, "contribution_plans": [{"account": "h"}, {"account": "later"}]}
        path = "people[0].contribution_plans[%d].until_age"
        found = [self.coded("contribution_plan_never_runs", path % i, {"people": [person]}) for i in (0, 1)]
        self.assertEqual([one["details"] for one in found], [{"name": "Pat", "account_kind": "hsa"}, {}])

    def finding(self, code: str, change: dict) -> tuple[dict, dict] | None:
        """The finding with a code for a 401(k) with other terms, and what the page says of it."""
        household = copy.deepcopy(self.edited[f"new in US: {PLAN}"])
        household["people"][0]["accounts"][-1] |= change
        found = [each for each in self.bridge.validate(household) if each["code"] == code]
        # A simulator that lists its codes has these two.
        self.assertTrue(found or not knows(code), (code, change))
        return (found[0], page_texts(found[:1])[0]) if found else None

    def test_a_match_typed_as_a_share_is_one_that_may_be_a_hundred_times_as_high(self):
        for typed, meant in ((0.5, "50"), (1, "100"), (1.5, "150")):
            with self.subTest(typed):
                terms = {"match_tiers": [{"match_pct": typed, "up_to_pay_pct": 6}]}
                if found := self.finding("fraction_percent", terms):
                    _, text = found
                    self.assertIsNone(unfit_words(text), text)
                    self.assertEqual(text["message"], f"A percentage, “Employer adds”, is only {typed:g}%.")
                    self.assertTrue(text["advice"].startswith(f"If you meant {meant}%, enter {meant}."), text)

    def test_a_match_of_nothing_is_named_as_in_the_form(self):
        if found := self.finding("unused_field", {"pretax_contrib_pct": 0}):
            finding, text = found
            self.assertTrue(finding["path"].endswith(".match_tiers"))
            self.assertIsNone(unfit_words(text), text)
            self.assertIn("“Employer adds”", text["message"])

    def test_a_warning_accepted_where_there_is_none(self):
        """Only a file or “Edit as text” has an entry of one place, which the page quotes."""
        household = copy.deepcopy(self.edited["new in US: unchanged"])
        household["people"][0]["jobs"][0]["raise_pct"] = 0.2
        for place in ("people[nobody].accounts[7].growth_pct", "people[0].jobs[0]", "economy.fx.pairs['USDCAD'].x"):
            with self.subTest(place):
                accepted = f"fraction_percent@{place}"
                household["meta"]["accepted_warnings"] = [accepted]
                (found,) = [f for f in self.bridge.validate(household) if f["path"] == "meta.accepted_warnings"]
                self.assertEqual((found["level"], found["code"]), ("warning", "unmatched_accepted_warning"))
                (text,) = page_texts([found])
                self.assertEqual(
                    text["message"],
                    f"The household accepts a warning, “{accepted}”, at a place that has no such warning.",
                )
                self.assertEqual(
                    text["advice"], "With “Edit as text”, correct the place or remove it, under “accepted_warnings”."
                )


if __name__ == "__main__":
    unittest.main()
