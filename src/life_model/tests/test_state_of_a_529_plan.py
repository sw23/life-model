# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The state that sponsors a 529 plan (``accounts[].plan_state``) is known only when it is given."""

import unittest

from ..countries.us.agents.plan529 import Plan529
from ..spec import build_model, dumps, loads, spec_from_model
from ..spec.migrate import migrate_data
from .spec_helpers import minimal, spec_of


def _household(**plan) -> dict:
    return minimal(accounts=[{"kind": "bank", "balance": 20000}, {"kind": "529", "balance": 5000, **plan}])


def _plan(data: dict) -> Plan529:
    return next(agent for agent in build_model(spec_of(data)).agents if isinstance(agent, Plan529))


class TestStateOfA529Plan(unittest.TestCase):
    def test_a_plan_without_one(self):
        plan = _plan(_household())
        self.assertIsNone(plan.state)
        self.assertNotIn("State", plan._repr_html_())
        self.assertIsNone(Plan529(plan.person, balance=100).state)

    def test_a_plan_of_new_york(self):
        plan = _plan(_household(plan_state="NY"))
        self.assertEqual(plan.state, "NY")
        self.assertIn("<li>State: NY</li>", plan._repr_html_())

    def test_a_saved_household_says_what_was_given(self):
        for given, written in (({}, None), ({"plan_state": "NY"}, "NY"), ({"plan_state": "UT"}, "UT")):
            with self.subTest(given):
                spec = spec_from_model(build_model(spec_of(_household(**given))))
                self.assertEqual(spec.people[0].accounts[1].plan_state, written)
                self.assertEqual("plan_state" in dumps(spec), bool(given))
                self.assertEqual(loads(dumps(spec)), spec)

    def test_a_file_is_not_migrated_for_it(self):
        data = {"spec_version": 2, **_household(plan_state="NY")}
        self.assertEqual(migrate_data(data), (data, []))


if __name__ == "__main__":
    unittest.main()
