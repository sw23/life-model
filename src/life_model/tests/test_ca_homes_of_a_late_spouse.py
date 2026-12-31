# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whether the homes of a spouse who died, or of somebody married later, count against a first-time home buyer.

Each test looks at this year and the four before it, for a home the person lived in that they "owned or jointly-owned"
or that their spouse owned:

* the Home Buyers' Plan (CRA, "How to participate in the Home Buyers' Plan"): "your current spouse or common-law partner
  (at the time of the withdrawal)";
* opening an FHSA (CRA, "Opening your FHSAs"): when the account is opened, the person did not live in a home their
  spouse owned, or "you do not have a spouse or common-law partner at the time you open the account";
* the home buyers' amount (CRA, line 31270): a home "that you (or your spouse or common-law partner) owned", for a home
  acquired by the person or that spouse.

So a home the couple owned together was the survivor's own and still counts. One that only the late spouse owned does
not count after the death: the survivor has no spouse then. CRA document 2019-0811881C6 says so of a widow who had lived in
the home of her late husband, for the Home Buyers' Plan and for the home buyers' amount. For the home buyers' amount it still does for a home bought
before the death.
"""

import unittest
from typing import ClassVar

import yaml

from ..api import build
from ..countries.ca.fhsa import opening_refusal
from ..countries.ca.first_home import owned_homes
from .test_ca_home_buyers_amount import buy, home, household
from .test_ca_housing import codes

NOT_QUALIFYING = "first_home_withdrawal_not_qualifying"
SELL = {"action": "sell_home", "person": "pat", "home": "old", "at": {"year": 2026, "month": 3}}


def die(year: int = 2027, month: int = 5) -> dict:
    return {"action": "die", "person": "pat", "at": {"year": year, "month": month}}


def widowed(*events: dict, joint: bool = True, end: int = 2028) -> dict:
    """Pat's home, sold in March 2026, and Pat's death."""
    owned = [home("old", 300000, purchase_year=2015, joint=joint)]
    return household(SELL, *events, robin=80000, owned=owned, end=end)


def robins(spec: dict, year: int = 2028) -> float:
    """Line 31270 of Robin's return for ``year``."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    robin = model.household.people["robin"]
    model.run()
    return robin.profile("CA").returns[year].detail.lines.get("T1:31270", 0.0)


class TestTheHomeBuyersAmount(unittest.TestCase):
    def buys(self, year: int = 2028, month: int = 5) -> dict:
        return buy(person="robin", year=year, month=month, joint=False)

    def test_a_home_the_couple_owned_together(self):
        self.assertEqual(robins(widowed(die(), self.buys())), 0)

    def test_when_the_four_years_are_over(self):
        # The home of 2026 is outside the years from 2027.
        self.assertEqual(robins(widowed(die(), self.buys(2031), end=2031), 2031), 10000)

    def test_a_home_only_the_late_spouse_owned(self):
        self.assertEqual(robins(widowed(die(), self.buys(), joint=False)), 10000)

    def test_a_home_bought_before_the_death(self):
        # Pat was Robin's spouse when Robin bought.
        for joint in (True, False):
            with self.subTest(joint=joint):
                spec = widowed(self.buys(2026, 5), die(2026, 8), joint=joint, end=2026)
                self.assertEqual(robins(spec, 2026), 0)

    def test_after_marrying_again(self):
        spec = widowed(die(), self.buys())
        (pat, robin) = spec["people"]
        spec["people"].append(
            {**robin, "id": "sam", "name": "Sam", "jobs": [], "accounts": [{**pat["accounts"][0], "id": "sams"}]}
        )
        spec["events"].append({"action": "marry", "person": "robin", "spouse": "sam", "at": {"year": 2028, "month": 2}})
        self.assertEqual(robins(spec), 0)

    def test_a_home_the_survivor_took_over_and_sold(self):
        sold = {"action": "sell_home", "person": "robin", "home": "old", "at": {"year": 2027, "month": 9}}
        for joint in (True, False):
            with self.subTest(joint=joint):
                owned = [home("old", 300000, purchase_year=2015, joint=joint)]
                spec = household(die(), sold, self.buys(), robin=80000, owned=owned, end=2028)
                self.assertEqual(robins(spec), 0)


class TestThePlans(unittest.TestCase):
    RRSP: ClassVar[dict] = {
        "kind": "rrsp",
        "country": "CA",
        "id": "rrsp",
        "balance": 90000,
        "growth_pct": 0,
        "opening_room": 0,
    }

    def survivor(self, joint: bool):
        """Robin at the start of 2028."""
        model = build(yaml.safe_dump(widowed(die(), joint=joint)), seed=1, checks="strict")
        while model.year < 2028:
            model.step()
        return model.household.people["robin"]

    def test_opening_an_fhsa(self):
        self.assertIn("lived in a home", opening_refusal(self.survivor(True), 2028, 1))
        self.assertIsNone(opening_refusal(self.survivor(False), 2028, 1))
        self.assertIsNone(opening_refusal(self.survivor(True), 2031, 1))

    def test_the_homes_that_count(self):
        self.assertEqual([one.own for one in owned_homes(self.survivor(True))], [True])
        self.assertEqual(owned_homes(self.survivor(False)), [])

    def with_a_withdrawal(self, joint: bool, *events: dict) -> dict:
        """Robin's Home Buyers' Plan withdrawal in April 2028, for a condo bought in May."""
        withdrawal = {
            "action": "hbp_withdrawal",
            "person": "robin",
            "account": "rrsp",
            "amount": 40000,
            "home": "condo",
        }
        bought = {**buy(person="robin", year=2028, joint=False), "canada": {"first_time_buyer": False}}
        spec = widowed(die(), {**withdrawal, "at": {"year": 2028, "month": 4}}, bought, *events, joint=joint)
        spec["people"][1]["accounts"].append(self.RRSP)
        spec["meta"]["accepted_warnings"] += ["opening_room_not_given"]
        return spec

    def test_a_home_buyers_plan_withdrawal(self):
        spec = self.with_a_withdrawal(False)
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        robin = model.household.people["robin"]
        model.run()
        self.assertAlmostEqual(robin.profile("CA").hbp.withdrawn, 40000, places=6)
        self.assertNotIn("T1:12900", robin.profile("CA").returns[2028].detail.lines)

    def test_the_validator_knows_the_same_homes(self):
        self.assertNotIn(NOT_QUALIFYING, codes(self.with_a_withdrawal(False)))
        self.assertIn(NOT_QUALIFYING, codes(self.with_a_withdrawal(True)))
        # Married again, the home of the first marriage still counts.
        spec = self.with_a_withdrawal(
            True, {"action": "marry", "person": "robin", "spouse": "sam", "at": {"year": 2027, "month": 9}}
        )
        (pat, robin) = spec["people"]
        sam = {"id": "sam", "name": "Sam", "jobs": [], "accounts": [{**pat["accounts"][0], "id": "sams"}]}
        spec["people"].append({**robin, **sam})
        self.assertIn(NOT_QUALIFYING, codes(spec))


class TestSomebodyMarriedLater(unittest.TestCase):
    """CRA, "Opening your FHSAs": no spouse's home counts when "you do not have a spouse or common-law partner at the time
    you open the account"."""

    def with_an_fhsa(self, married: int) -> dict:
        """Robin opens a first FHSA in April 2028, and marries Pat, who owns a home, in June of ``married``."""
        spec = household(robin=80000, owned=[home("old", 300000, purchase_year=2015)], end=2029)
        del spec["relationships"]
        fhsa = {"kind": "fhsa", "country": "CA", "id": "fhsa", "balance": 0, "growth_pct": 0}
        opened = {"action": "add_account", "person": "robin", "account": fhsa, "at": {"year": 2028, "month": 4}}
        marry = {"action": "marry", "person": "robin", "spouse": "pat", "at": {"year": married, "month": 6}}
        spec["events"] = [opened, marry]
        return spec

    def test_the_homes_of_somebody_married_after_the_account_is_opened(self):
        self.assertNotIn("fhsa_cannot_open", codes(self.with_an_fhsa(2029)))
        self.assertIn("fhsa_cannot_open", codes(self.with_an_fhsa(2027)))

    def test_the_run_agrees(self):
        for married, refused in ((2029, False), (2027, True)):
            with self.subTest(married=married):
                spec = self.with_an_fhsa(married)
                spec["events"] = spec["events"][1:]
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                while (model.year, model.month) < (2028, 4):
                    model.step()
                self.assertEqual(opening_refusal(model.household.people["robin"], 2028, 4) is not None, refused)


if __name__ == "__main__":
    unittest.main()
