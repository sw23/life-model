# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a saved household says of the homes sold (``canada.last_lived_in_own_home``) after a spouse died: a joint home that the
survivor still has was not sold."""

import unittest
import warnings

import yaml

from ..api import build
from ..spec import dumps, loads, spec_from_model
from .test_ca_housing import home, sale, two_people

DEATH = {"action": "die", "person": "pat", "at": {"year": 2026, "month": 5}}


class TestTheHomesSold(unittest.TestCase):
    def _saved(self, *events, homes=("house",), months=16) -> list:
        """What the household says of Sam, saved after ``months``."""
        owned = [home(name, 300_000, purchase_year=2020 - k) for k, name in enumerate(homes)]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build(yaml.safe_dump(two_people(owned, [], [*events, DEATH], end=2028)), seed=1)
            for _ in range(months):
                model.step()
            block = loads(dumps(spec_from_model(model))).canada
        return [(one.person, one.year) for one in (block and block.last_lived_in_own_home) or ()]

    def test_a_home_that_the_survivor_keeps(self):
        for months in (5, 8, 12, 16):
            with self.subTest(months=months):
                self.assertEqual(self._saved(months=months), [])

    def test_a_home_that_the_survivor_sold(self):
        self.assertEqual(self._saved(sale("house", 2027, 3) | {"person": "sam"}), [("sam", 2027)])

    def test_a_home_that_the_couple_sold_before_the_death(self):
        for month in (3, 5):  # (5: that of the death)
            with self.subTest(month=month):
                self.assertEqual(self._saved(sale("house", 2026, month)), [("sam", 2026)])

    def test_one_sold_and_one_kept(self):
        self.assertEqual(self._saved(sale("cabin", 2026, 3), homes=("house", "cabin")), [("sam", 2026)])


if __name__ == "__main__":
    unittest.main()
