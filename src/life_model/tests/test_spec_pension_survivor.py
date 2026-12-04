# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A spec pension's survivor reduction takes a percent from 0 to 100 or ``"actuarial"``."""

import unittest

from pydantic import ValidationError

from .spec_helpers import minimal, spec_of


def _with_pension(reduction) -> dict:
    data = minimal()
    data["people"][0]["accounts"].append(
        {
            "kind": "pension",
            "id": "pension",
            "company": "Acme",
            "vesting_years": 0,
            "benefit_annual": 24000,
            "start_age": 65,
            "survivor_reduction_pct": reduction,
        }
    )
    return data


class TestSurvivorReduction(unittest.TestCase):
    def test_actuarial_is_accepted(self):
        pension = spec_of(_with_pension("actuarial")).people[0].accounts[-1]
        self.assertEqual(pension.survivor_reduction_pct, "actuarial")

    def test_a_percent_is_accepted(self):
        pension = spec_of(_with_pension(10)).people[0].accounts[-1]
        self.assertEqual(pension.survivor_reduction_pct, 10)

    def test_a_percent_above_100_is_refused(self):
        with self.assertRaises(ValidationError) as caught:
            spec_of(_with_pension(150))
        self.assertIn("less_than_equal", {error["type"] for error in caught.exception.errors()})


if __name__ == "__main__":
    unittest.main()
