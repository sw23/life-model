# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Long chains of events of one day: the order is found in time that grows with their number."""

import random
import time
import unittest
from types import SimpleNamespace

from ..spec import validate_spec
from ..spec.firing import FiringOrder, along
from .spec_helpers import fixture_config, minimal, spec_of


def _chain(count: int, relative_to: int) -> list[dict]:
    """``count`` job changes of one day: each stops the job the one before starts, and is timed relative to the one
    ``relative_to`` before."""
    events = []
    for i in range(count):
        at = {"relative": {"after": f"e{i - relative_to}", "years": 0}} if i >= relative_to else "2027-03"
        new = {"id": f"n{i}", "company": "Next", "salary_annual": 1000, "raise_pct": 1}
        job = f"n{i - 1}" if i else "job"
        events.append(
            {
                "id": f"e{i}",
                "action": "change_job",
                "person": "alex",
                "at": at,
                "job": job,
                "stop": True,
                "new_job": new,
            }
        )
    return events


class TestALongChain(unittest.TestCase):
    def _spec(self, events: list[dict]):
        data = minimal()
        data["meta"]["end_year"] = 2028
        data["events"] = events
        return spec_of(data)

    def test_an_event_that_follows_the_two_before_it(self):
        """Following each event's two reasons separately would take 1.6 times as long for each event more."""
        for count in (24, 60):
            spec = self._spec(_chain(count, 2))
            begun = time.perf_counter()
            found = [f for f in validate_spec(spec, config=fixture_config()) if f.level == "error"]
            self.assertEqual(found, [])
            self.assertLess(time.perf_counter() - begun, 5)

    def test_the_order_is_the_chains(self):
        spec = self._spec(random.Random(1).sample(_chain(40, 2), 40))
        asked = []

        def natural(event):
            asked.append(event.id)
            return "the day", (spec.events.index(event),)

        order = FiringOrder(spec.events, natural)
        self.assertEqual([e.id for e in sorted(spec.events, key=order.key)], [f"e{i}" for i in range(40)])
        self.assertEqual(len(asked), 40)

    def test_a_chain_is_walked_once(self):
        """However many of its events are asked for: each event's anchor is looked up a few times, not once for each after it."""
        asked = []

        class Events(dict):
            def get(self, name, default=None):
                asked.append(name)
                return super().get(name, default)

        events = [event for event in self._spec(_chain(2000, 1)).events]
        by_id, places = Events({event.id: event for event in events}), {}
        for event in reversed(events):
            along(event, by_id, places, lambda _, before: 0 if before is None else before + 1)
        self.assertEqual([places[id(event)] for event in events], list(range(2000)))
        self.assertLess(len(asked), 3 * 2000)

    def test_a_chain_longer_than_the_call_stack(self):
        spec = self._spec(_chain(1200, 1))
        order = FiringOrder(spec.events, lambda event: ("the day", (int(event.id[1:]),)))
        keys = [order.key(event) for event in spec.events]
        self.assertEqual(keys, sorted(keys))

    def test_a_circle_leaves_every_event_a_place(self):
        """Three events each timed relative to the next: the first to fire by its own date goes last."""
        events = [
            SimpleNamespace(id=name, action="x", at=SimpleNamespace(relative=SimpleNamespace(after=after)))
            for name, after in (("a", "b"), ("b", "c"), ("c", "a"))
        ]
        order = FiringOrder(events, lambda event: ("the day", (event.id,)))
        self.assertEqual([e.id for e in sorted(events, key=order.key)], ["c", "b", "a"])


if __name__ == "__main__":
    unittest.main()
