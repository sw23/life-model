# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A person's like accounts are drawn one after the other: in a household saved after an inheritance, in the order the run
would have gone on in (``people[].account_order``), not in that of their ids."""

import unittest

from ..spec import HouseholdSpec
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, person


def ira(name: str, growth: float) -> dict:
    return {"kind": "traditional_ira", "id": name, "balance": 300_000, "growth_pct": growth}


class TestTheOrder(SavedHouseholdCase):
    def couple(self) -> dict:
        john = person("John", "1957-03", [bank(1_000), ira("a", 8)], spend=30_000)
        jane = person("Jane", "1959-05", [bank(1_000), ira("z", 1)], spend=60_000)
        return household(john, jane, married=True, end=2032, events=[event("die", "john", 2027, 3)])

    def test_an_inherited_account_comes_after_ones_own(self):
        saved = self.assert_goes_on(self.couple(), 6, 14, 15, 20, 24, 40)
        self.assertEqual([saved[k].people[-1].account_order for k in (6, 24, 40)], [None, ["z", "a"], ["z", "a"]])
        again = saved[24].model_dump(mode="json", by_alias=True, exclude_none=True)
        self.assertEqual(self.saves(again, 12)[1][12].people[0].account_order, ["z", "a"])

    def test_it_names_all_of_a_kind(self):
        jane = person("Jane", "1959-05", [bank(), ira("a", 1), ira("b", 2), ira("c", 3)])
        for order, code in (
            (["c", "a", "b"], None),
            (["c", "a"], "account_order_incomplete"),
            (["x"], "unknown_reference"),
        ):
            found = {
                one.code
                for one in validate_spec(HouseholdSpec.model_validate(household(jane | {"account_order": order})))
            }
            with self.subTest(order=order):
                self.assertEqual(found & {"account_order_incomplete", "unknown_reference"}, {code} - {None})


if __name__ == "__main__":
    unittest.main()
