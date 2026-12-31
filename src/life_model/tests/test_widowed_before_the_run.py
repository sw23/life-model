# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``relationships.widowed`` states a spouse's death up to the end of the run's first year, which the run takes as past from its
first month; a later one is an error."""

import unittest

from ..spec import build_household, validate_spec
from .spec_helpers import fixture_config, minimal, spec_of


def _widowed(start: str | None = None, **died) -> dict:
    data = minimal(children=[{"name": "Kid", "birth_year": 2017, "cost_override_annual": 0}])
    data["meta"]["end_year"] = 2030
    if start is not None:
        data["meta"]["start"] = start
    data["relationships"] = {"widowed": [{"person": "alex", **died}]}
    return data


def _taxes(data: dict) -> list[float]:
    frame = build_household(spec_of(data), config=fixture_config(), seed=1).model.run().model_frame
    return [round(tax) for tax in frame["Federal Taxes"]]


class TestWidowed(unittest.TestCase):
    def test_a_death_after_the_first_year_is_refused(self):
        for start in (None, "2026-05"):
            for died, refused in (
                ({"year": 2025}, False),
                ({"year": 2026}, False),
                ({"year": 2026, "month": 1}, False),
                ({"year": 2026, "month": 5}, False),
                ({"year": 2026, "month": 8}, False),
                ({"year": 2027}, True),
                ({"year": 2027, "month": 1}, True),
            ):
                with self.subTest(died, start=start):
                    data = _widowed(start, **died)
                    found = [f for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
                    self.assertEqual([f.code for f in found], ["widowed_after_start"] if refused else [])
                    if refused:
                        self.assertEqual(found[0].path, "relationships.widowed[0].year")
                        self.assertIn("from its first month", found[0].message)

    def test_the_month_does_not_change_the_returns(self):
        """A death in the first year, later than its first month, is one the run starts with."""
        taxes = _taxes(_widowed(year=2026))
        self.assertEqual(_taxes(_widowed(year=2026, month=8)), taxes)
        self.assertLess(taxes[1], taxes[0])  # (a qualifying surviving spouse in the two years after the death's)


if __name__ == "__main__":
    unittest.main()
