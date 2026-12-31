# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A Canadian household saved during a run loads again: an event still to come on an account that is no longer of the kind the event
takes, or will not be by its date, does nothing, and is left out of what is saved.

An RRSP ends by December 31 of the year its owner turns 71 (Information Circular IC72-22, paragraph 11), and one left to a spouse
past that year goes on as their RRIF (Interpretation Bulletin IT-500R, paragraph 27). An FHSA ends by December 31 of the year with the 15th anniversary of its opening (Income Tax Act, s.146.6(1),
"maximum participation period").
"""

import unittest

import yaml

from ..api import build
from ..spec import build_model, dumps, loads, spec_from_model
from ..spec.schema import HouseholdSpec
from ..spec.validate import validate_spec
from .test_ca_accounts import account
from .test_ca_death import household
from .test_ca_first_home import saver


def event(action: str, year: int, month: int = 4, person: str = "pat", **fields) -> dict:
    return {"action": action, "person": person, "at": {"year": year, "month": month}, **fields}


def errors(spec) -> list:
    return [(one.path, one.code) for one in validate_spec(spec) if one.level == "error"]


class TestASavedHouseholdLoads(unittest.TestCase):
    def saves(self, spec: dict) -> dict:
        """The actions left in ``spec`` when it is saved after each month: every save must load."""
        spec["meta"]["accepted_warnings"].append("cash_not_invested")
        self.assertEqual(errors(spec), [])
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        left = {}
        while True:
            model.step()
            if model.is_finished:
                return left
            saved = loads(dumps(spec_from_model(model)))
            now = (model.year, model.month)
            self.assertEqual(errors(saved), [], now)
            left[now] = [one.action for one in saved.events]

    def left_to_robin(self, birth: str, *events) -> dict:
        """Pat, born in 1968, dies in October 2028 with a conversion of the RRSP to come in 2031. Robin was born in ``birth``."""
        spec = household(account("rrsp", balance=50000), married=True, end=2032, birth="1968-08")
        spec["people"][1] |= {"birth": birth, "age": 2026 - int(birth[:4]) - 1}
        spec["events"] = [event("die", 2028, 10), event("convert_rrsp_to_rrif", 2031, account="rrsp"), *events]
        return self.saves(spec)

    def test_a_conversion_after_the_survivors_71st_year(self):
        """Robin turns 71 in 2029."""
        left = self.left_to_robin("1958-03")
        self.assertEqual(left[(2028, 10)], ["convert_rrsp_to_rrif", "die"])
        self.assertEqual(left[(2028, 11)], [])
        self.assertEqual(left[(2030, 1)], [])

    def test_a_conversion_of_what_became_the_survivors_rrif_at_the_death(self):
        self.assertEqual(self.left_to_robin("1950-03")[(2028, 11)], [])

    def test_a_conversion_the_survivor_can_still_make(self):
        left = self.left_to_robin("1966-03")
        self.assertEqual(left[(2028, 11)], ["convert_rrsp_to_rrif"])
        self.assertEqual(left[(2031, 5)], [])

    def test_a_conversion_after_the_survivors_own(self):
        """Robin converts every RRSP in 2030, Pat's included."""
        left = self.left_to_robin("1966-03", event("convert_rrsp_to_rrif", 2030, person="robin"))
        self.assertEqual(left[(2028, 11)], ["convert_rrsp_to_rrif"])
        self.assertEqual(left[(2030, 5)], [])

    def test_a_conversion_of_every_rrsp_is_kept(self):
        """It names no account, and neither has the TFSA beside the RRSP an id."""
        unnamed = {**account("tfsa", balance=1000), "id": None}
        spec = saver(account("rrsp", balance=1000), unnamed, end=2028, events=[event("convert_rrsp_to_rrif", 2028)])
        self.assertEqual(self.saves(spec)[(2027, 1)], ["convert_rrsp_to_rrif"])

    def test_events_on_an_fhsa_that_has_closed(self):
        """Opened in 2023, it closes at the end of 2038, when it becomes an RRSP."""
        fhsa = account("fhsa", balance=20000, opening_room=0, canada={"opened": 2023, "contributed": 20000})
        for late in (
            event("fhsa_withdrawal", 2039, account="fhsa"),
            event("fhsa_transfer", 2039, account="fhsa", to="rrsp"),
            event("fhsa_transfer", 2039, account="rrsp", to="fhsa"),
        ):
            with self.subTest(late["action"], leaves=late["account"]):
                left = self.saves(saver(fhsa, account("rrsp", balance=1000), end=2039, events=[late]))
                self.assertEqual(left[(2038, 12)], [late["action"]])
                self.assertEqual(left[(2039, 1)], [])

    def test_an_event_timed_by_one_that_is_left_out_keeps_its_date(self):
        after = event("one_time_expense", 2031, person="robin", amount=100, name="a present")
        after["at"] = {"relative": {"after": "conversion", "years": 0}}
        spec = household(account("rrsp", balance=50000), married=True, end=2032, birth="1968-08")
        spec["people"][1] |= {"birth": "1958-03", "age": 67}
        spec["events"] = [
            event("die", 2028, 10),
            event("convert_rrsp_to_rrif", 2031, account="rrsp", id="conversion"),
            after,
        ]
        self.assertEqual(self.saves(spec)[(2028, 11)], ["one_time_expense"])


class TestTheOrderOfTheEvents(unittest.TestCase):
    """An event that converts every RRSP converts those there are."""

    def spec(self, *events) -> dict:
        opening = event("add_account", 2028, person="pat", account=account("rrsp", id="r2"))
        return saver(account("rrsp", balance=1000), end=2030, birth="1965-03", events=[opening, *events])

    def test_an_rrsp_opened_after_every_rrsp_was_converted(self):
        spec = self.spec(event("convert_rrsp_to_rrif", 2027), event("convert_rrsp_to_rrif", 2029, account="r2"))
        self.assertEqual(errors(spec), [])
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        kinds = {}
        while not model.is_finished:
            model.step()
            held = model.registries.registered_accounts.get_all_items()
            kinds[(model.year, model.month)] = [one.kind.code for one in held]
        self.assertEqual(kinds[(2028, 5)], ["rrif", "rrsp"])
        self.assertEqual(kinds[(2029, 5)], ["rrif", "rrif"])

    def test_an_rrsp_opened_before_every_rrsp_was_converted(self):
        late = [event("convert_rrsp_to_rrif", 2029), event("convert_rrsp_to_rrif", 2030, account="r2")]
        self.assertEqual(errors(self.spec(*late)), [("events[2]", "event_after_rrsp_became_rrif")])

    def test_a_conversion_before_the_rrsp_is_opened_is_refused(self):
        """A household built without the validator runs, and the event does nothing."""
        spec = self.spec(event("convert_rrsp_to_rrif", 2027, account="r2"))
        self.assertEqual(errors(spec), [("events[1].account", "event_order")])
        model = build_model(HouseholdSpec.model_validate(spec), seed=1, check=False)
        model.run()
        self.assertEqual(model.household.items["r2"].kind.code, "rrsp")
        self.assertTrue(any("has not opened r2 yet" in one.message for one in model.event_log.list))


if __name__ == "__main__":
    unittest.main()
