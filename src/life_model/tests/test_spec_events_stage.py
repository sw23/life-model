# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ``events`` extraction stage (``SpecFragment.extractors``): of the events still to come of a household saved during a run, a
country names those that do nothing by now, and they are left out. The stub country ZZ calls off its grants."""

import unittest
from unittest import mock

from ..spec.extract import _Extractor, spec_from_model
from .test_spec_country_hooks import build, register_fragments, spec_with

GRANT = {"action": "zz_grant", "id": "grant", "person": "rae", "at": {"year": 2027, "month": 3}, "amount": 500}
TIMED = {
    "action": "one_time_expense",
    "person": "rae",
    "at": {"relative": {"after": "grant", "years": 0}},
    "amount": 100,
}
CALLS: list = []


def grants(context) -> list:
    CALLS.append(context)
    return [event for event in context.household.events if event.action == "zz_grant"]


class TestTheEventsStage(unittest.TestCase):
    def saved(self, *events, steps: int = 1):
        CALLS.clear()
        register_fragments(self, zz={"extractors": {"events": grants}})
        model = build(spec_with(events=list(events)))
        for _ in range(steps):
            model.step()
        # The stub exchange rates are a config without a scenario file.
        with mock.patch.object(_Extractor, "economy", return_value=None):
            return spec_from_model(model)

    def test_the_events_named_are_left_out(self):
        saved = self.saved(GRANT, TIMED)
        ((context,), household) = CALLS, CALLS[0].household
        self.assertIsNone(context.person)
        self.assertEqual(sorted(event.action for event in household.events), ["one_time_expense", "zz_grant"])
        (kept,) = saved.events
        self.assertEqual((kept.action, kept.at.year, kept.at.month), ("one_time_expense", 2027, 3))

    def test_a_household_that_has_not_run_is_written_as_it_is(self):
        self.assertEqual(len(self.saved(GRANT, TIMED, steps=0).events), 2)
        self.assertEqual(CALLS, [])


if __name__ == "__main__":
    unittest.main()
