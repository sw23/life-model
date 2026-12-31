# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A ``convert_rrsp_to_rrif`` event without an account converts every RRSP of the person: it is refused when there can be none."""

import unittest
import warnings

import yaml

from ..api import build
from ..spec import spec_from_model
from ..spec.validate import validate_spec
from .spec_helpers import minimal
from .test_ca_accounts import account
from .test_ca_first_home import saver

EVENT = {"action": "convert_rrsp_to_rrif", "at": {"year": 2027}}


def refused(spec) -> list[tuple[str, str]]:
    return [(f.path, f.message) for f in validate_spec(spec) if f.code == "no_rrsp_account" and f.level == "error"]


class TestNothingToConvert(unittest.TestCase):
    def test_somebody_in_the_united_states(self):
        ((path, message),) = refused(minimal() | {"events": [{**EVENT, "person": "alex"}]})
        self.assertEqual(path, "events[0]")
        self.assertEqual(
            message,
            "Alex has nothing to convert: neither they nor a spouse have a Canadian RRSP (rrsp or spousal_rrsp).",
        )

    def test_somebody_in_canada(self):
        event = {**EVENT, "person": "pat"}
        self.assertEqual(len(refused(saver(account("tfsa", balance=1), events=[event]))), 1)
        for held in (account("rrsp", balance=1), account("fhsa", balance=0)):
            with self.subTest(kind=held["kind"]):
                self.assertEqual(refused(saver(held, events=[event])), [])

    def test_an_rrsp_opened_in_the_run(self):
        opens = {"action": "add_account", "person": "pat", "at": {"year": 2026}, "account": account("rrsp", balance=1)}
        self.assertEqual(refused(saver(events=[opens, {**EVENT, "person": "pat"}])), [])

    def test_an_event_that_is_left_out_of_a_saved_household(self):
        events = [
            {**EVENT, "person": "pat", "at": {"year": 2026, "month": 3}},
            {**EVENT, "person": "pat", "at": {"year": 2027}},
        ]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build(yaml.safe_dump(saver(account("rrsp", balance=50000), end=2028, events=events)), seed=1)
            for _ in range(4):
                model.step()
            saved = spec_from_model(model)
        self.assertEqual([one.kind for one in saved.people[0].accounts], ["bank", "rrif"])
        self.assertEqual(saved.events, [])
        self.assertEqual(refused(saved), [])


if __name__ == "__main__":
    unittest.main()
