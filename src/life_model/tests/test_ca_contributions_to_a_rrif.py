# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An event that contributes to a RRIF does nothing, so the validator refuses it.

The CRA's page "Setting up a RRIF": "Once the RRIF is established, there can be no more contributions made to the plan".
Information Circular IC72-22, paragraph 11: an RRSP "must mature no later than the end of the year in which the annuitant reaches 71
years of age".
"""

import unittest

import yaml

from ..api import build
from ..spec import dumps, loads, spec_from_model, validate_spec
from .test_ca_accounts import account
from .test_ca_events_of_saved_households import errors, event
from .test_ca_first_home import saver

CONTRIBUTIONS = ({"action": "contribute", "amount": 1000}, {"action": "change_contribution", "amount_annual": 1200})


class TestAContributionToARrif(unittest.TestCase):
    def spec(self, kind: str, year: int, birth: str = "1960-03", **fields) -> dict:
        fields = {"account": kind, **fields}
        return saver(account(kind, balance=50000), end=2034, birth=birth, events=[event(year=year, **fields)])

    def found(self, spec: dict) -> list:
        return errors(loads(yaml.safe_dump(spec)))

    def test_into_a_rrif(self):
        for contribution in CONTRIBUTIONS:
            with self.subTest(**contribution):
                found = self.found(self.spec("rrif", 2027, **contribution))
                self.assertEqual(found, [("events[0].account", "rrif_takes_no_contributions")])

    def test_into_a_rrif_that_an_event_opens(self):
        opening = event("add_account", 2027, account=account("rrif", balance=5000))
        spec = self.spec("rrsp", 2028, account="rrif", **CONTRIBUTIONS[0])
        spec["events"].insert(0, opening)
        self.assertEqual(self.found(spec), [("events[1].account", "rrif_takes_no_contributions")])

    def test_into_an_rrsp_that_is_one_by_then(self):
        """Pat turns 71 in 2031."""
        for contribution in CONTRIBUTIONS:
            with self.subTest(**contribution):
                self.assertEqual(self.found(self.spec("rrsp", 2031, **contribution)), [])
                late = self.found(self.spec("rrsp", 2032, **contribution))
                self.assertEqual(late, [("events[0]", "event_after_rrsp_became_rrif")])
                spec = self.spec("rrsp", 2029, **contribution)
                spec["events"].insert(0, event("convert_rrsp_to_rrif", 2028, account="rrsp"))
                self.assertEqual(self.found(spec), [("events[1]", "event_after_rrsp_became_rrif")])

    def test_the_message_names_the_event(self):
        """The action is a verb: "the event ('contribute') comes too late", as for a withdrawal."""
        for contribution in CONTRIBUTIONS:
            (finding,) = [
                one
                for one in validate_spec(loads(yaml.safe_dump(self.spec("rrsp", 2032, **contribution))))
                if one.level == "error"
            ]
            self.assertTrue(
                finding.message.startswith(f"the event ('{contribution['action']}') comes too late: "), finding.message
            )

    def test_a_household_saved_after_the_conversion_loads(self):
        """The contribution still to come is left out once a survivor holds the RRSP as a RRIF."""
        for contribution in CONTRIBUTIONS:
            with self.subTest(**contribution):
                spec = self.spec("rrsp", 2030, **contribution)
                model = build(yaml.safe_dump(spec), seed=1)
                while model.year < 2028:
                    model.step()
                rrsp = model.household.items["rrsp"]
                saved = loads(dumps(spec_from_model(model)))
                self.assertEqual([one.action for one in saved.events], [contribution["action"]])
                from ..countries.ca.accounts import convert

                convert(rrsp, "rrif")
                saved = loads(dumps(spec_from_model(model)))
                self.assertEqual(saved.events, [])
                self.assertEqual(errors(saved), [])


if __name__ == "__main__":
    unittest.main()
