# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A ``move`` event inside Canada: within Ontario it changes nothing but the address, and another province is refused by its name, as
a ``residency`` entry is. Only a move across the border is refused as one."""

import unittest

import yaml

from ..api import build
from ..spec import loads
from ..spec.validate import validate_spec
from .test_ca_payroll import employee


def moved(end: int = 2027, **place) -> dict:
    spec = employee()
    spec["meta"]["end_year"] = end
    if place:
        spec["events"] = [{"action": "move", "person": "pat", "at": {"year": 2026, "month": 5}, **place}]
    return spec


def refused(spec: dict) -> "list[tuple[str, str, str]]":
    return [(f.path, f.code, f.message) for f in validate_spec(loads(yaml.safe_dump(spec))) if f.level == "error"]


class TestMovesWithinCanada(unittest.TestCase):
    def test_within_ontario(self):
        totals = []
        for place in ({}, {"province": "ON"}, {"country": "CA", "province": "ON"}):
            with self.subTest(place=place):
                self.assertEqual(refused(moved(**place)), [])
                model = build(yaml.safe_dump(moved(**place)), seed=1, checks="strict")
                model.run()
                returns = model.household.people["pat"].profile("CA").returns
                bank = model.household.items["bank"]
                totals.append(([returns[year].total for year in (2026, 2027)], bank.balance))
        self.assertEqual(totals[0], totals[1])
        self.assertEqual(totals[0], totals[2])

    def test_to_another_province(self):
        """The finding is that of a dated residence."""
        ((path, code, message),) = refused(moved(country="CA", province="AB"))
        self.assertEqual((path, code), ("events[0].province", "unknown_region"))
        self.assertIn("no tax pack for Alberta (AB)", message)
        spec = moved()
        spec["people"][0]["residency"].append({"from": "2026-05", "country": "CA", "province": "AB"})
        ((_, code_of_residence, residence),) = refused(spec)
        self.assertEqual((code_of_residence, residence), (code, message))

    def test_without_a_province(self):
        self.assertEqual([found[:2] for found in refused(moved(country="CA"))], [("events[0]", "missing_region")])

    def test_across_the_border(self):
        spec = moved(country="US", state="WA")
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}}}
        ((_, code, message),) = refused(spec)
        self.assertEqual(code, "country_data_incomplete")
        self.assertIn("a Canadian residence for part of the run", message)


if __name__ == "__main__":
    unittest.main()
