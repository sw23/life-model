# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The home of a ``buy_home`` event is bought in the event's month: a ``purchase_year`` of its own says nothing more, or
something else."""

import unittest

from ..spec import HouseholdSpec, validate_spec
from .spec_helpers import minimal


def _findings(purchase_year, at) -> list:
    home = {"kind": "home", "id": "home", "purchase_price": 100_000, "expenses": {}}
    home |= {} if purchase_year is None else {"purchase_year": purchase_year}
    data = minimal(jobs=[])
    data["events"] = [{"action": "buy_home", "person": "alex", "at": at, "home": home}]
    found = [one for one in validate_spec(HouseholdSpec.model_validate(data)) if "purchase_year" in one.path]
    return [(one.level, one.path, one.code) for one in found]


class TestThePurchaseYearOfAnEventsHome(unittest.TestCase):
    def test_without_one(self):
        self.assertEqual(_findings(None, {"year": 2027, "month": 3}), [])

    def test_one_that_says_the_same(self):
        found = [("warning", "events[0].home.purchase_year", "event_home_purchase_year")]
        for given, at in (
            (2027, {"year": 2027, "month": 3}),
            ("2027-03", {"year": 2027, "month": 3}),
            ("2027-01", {"year": 2027}),
            (2027, {"age": 41}),
        ):
            with self.subTest(given=given, at=at):
                self.assertEqual(_findings(given, at), found)

    def test_one_that_says_something_else(self):
        found = [("error", "events[0].home.purchase_year", "event_home_purchase_year")]
        for given in (2020, "2020-07", "2027-04", "2030-01", 2028):
            with self.subTest(given=given):
                self.assertEqual(_findings(given, {"year": 2027, "month": 3}), found)

    def test_the_message(self):
        data = {"kind": "home", "id": "home", "purchase_price": 100_000, "expenses": {}, "purchase_year": 2020}
        spec = minimal(jobs=[])
        spec["events"] = [{"action": "buy_home", "person": "alex", "at": {"year": 2027, "month": 3}, "home": data}]
        (found,) = [one for one in validate_spec(HouseholdSpec.model_validate(spec)) if one.level == "error"]
        self.assertEqual(found.message, "the event buys the home in 2027-03, not in 2020.")
        self.assertIn("leave purchase_year out", found.fix)


if __name__ == "__main__":
    unittest.main()
