# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Events timed relative to one another in a chain of any length: the validator and the builder resolve them without recursion,
to the date the first one has."""

import sys
import unittest

from ..spec import build_household, validate_spec
from ..spec.validate import _SpecChecker
from .spec_helpers import fixture_config, minimal, spec_of


def _chain(length: int, first, years: int = 0, action: str = "one_time_expense") -> dict:
    data = minimal()
    data["meta"]["end_year"] = 2028
    data["people"][0]["birth"] = "1985-09"
    spend = {"action": "one_time_expense", "person": "alex", "amount": 1}
    events = [{**({"action": "die", "person": "alex"} if action == "die" else spend), "at": first, "id": "e0"}]
    for i in range(1, length):
        at = {"relative": {"after": f"e{i - 1}", "years": years}}
        events.append({**spend, "at": at, "id": f"e{i}"})
    data["events"] = events
    return data


class TestLongChains(unittest.TestCase):
    def _dates(self, built) -> list[tuple]:
        return [(event.year, event.month, event.day) for event in built.life_events.life_events]

    def test_a_chain_longer_than_the_stack(self):
        length = sys.getrecursionlimit() + 200
        data = _chain(length, {"year": 2027, "month": 5, "day": 9})
        data["events"].reverse()
        self.assertEqual([f for f in validate_spec(data, config=fixture_config()) if f.level == "error"], [])
        built = build_household(spec_of(data), config=fixture_config())
        self.assertEqual(self._dates(built), [(2027, 5, 9)] * length)

    def test_the_month_comes_from_the_first(self):
        """A ``die`` event without a month is in the birth month, and so are the events after it."""
        for first, action, month in (
            ({"year": 2027, "month": 5}, "one_time_expense", 5),
            ({"age": 42}, "one_time_expense", 9),
            ({"year": 2027}, "one_time_expense", None),
            ({"year": 2027}, "die", 9),
        ):
            spec = spec_of(_chain(4, first, action=action))
            checker = _SpecChecker(spec, fixture_config())
            by_id = {event.id: event for event in spec.events}
            for event in (spec.events[3], spec.events[0], spec.events[2]):
                with self.subTest(first=first, action=action, event=event.id):
                    self.assertEqual(checker.event_month(event, by_id), month)
                    self.assertEqual(checker.resolve(event.at, event.person, by_id), 2027)

    def test_the_years_add_up(self):
        data = _chain(3, {"year": 2026, "month": 5}, years=1)
        self.assertEqual([f for f in validate_spec(data, config=fixture_config()) if f.level == "error"], [])
        built = build_household(spec_of(data), config=fixture_config())
        self.assertEqual(self._dates(built), [(2026, 5, None), (2027, 5, None), (2028, 5, None)])

    def test_a_circle_is_an_error(self):
        data = _chain(3, 2027)
        data["events"][0]["at"] = {"relative": {"after": "e2", "years": 0}}
        found = [f.code for f in validate_spec(data, config=fixture_config()) if f.level == "error"]
        self.assertEqual(found, ["event_cycle"] * 3)


if __name__ == "__main__":
    unittest.main()
