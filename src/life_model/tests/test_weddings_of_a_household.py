# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A wedding is of two living people of the household, neither of whom has a living spouse then."""

import copy
import unittest
import warnings

from ..spec import build_household, validate_spec
from .spec_helpers import fixture_config, minimal, spec_of

PAIR = {"spouses": ["alex", "sam"]}


def _household(*weddings: dict, marriages: list | None = None, people: dict | None = None, events: list | None = None):
    """Alex, Sam and Pat, each with a bank account and a budget, in 2026-2032."""
    data = copy.deepcopy(minimal())
    data["meta"]["end_year"] = 2032
    alex = data["people"][0]
    data["people"] = []
    for pid, name in (("alex", "Alex"), ("sam", "Sam"), ("pat", "Pat")):
        person = {**copy.deepcopy(alex), "id": pid, "name": name, **(people or {}).get(pid, {})}
        person["accounts"] = [{"kind": "bank", "id": f"bank_{pid}", "balance": 100000, "interest_pct": 0}]
        person["jobs"] = []
        data["people"].append(person)
    data["relationships"] = {"marriages": marriages or []}
    data["events"] = [*weddings, *(events or [])]
    return data


def _marry(person: str, spouse: str, at="2028-06") -> dict:
    return {"action": "marry", "person": person, "spouse": spouse, "at": at}


def _die(person: str, at) -> dict:
    return {"action": "die", "person": person, "at": at}


def _findings(data: dict) -> list[tuple[str, str, str]]:
    codes = ("marriage_to_self", "married_twice", "marriage_while_married", "marriage_after_death")
    found = validate_spec(data, config=fixture_config())
    return [(f.level, f.code, f.path) for f in found if f.code in codes or f.level == "error"]


class TestWeddings(unittest.TestCase):
    def test_a_person_does_not_marry_themselves(self):
        self.assertEqual(_findings(_household(_marry("alex", "alex"))), [("error", "marriage_to_self", "events[0]")])
        alone = _household(marriages=[{"spouses": ["alex", "alex"]}])
        self.assertEqual(_findings(alone), [("error", "marriage_to_self", "relationships.marriages[0]")])

    def test_somebody_with_a_living_spouse_does_not_marry(self):
        for name, data, path in (
            ("the spouse", _household(_marry("pat", "sam"), marriages=[PAIR]), "events[0]"),
            ("the person", _household(_marry("sam", "pat"), marriages=[PAIR]), "events[0]"),
            ("two events", _household(_marry("alex", "sam", 2029), _marry("pat", "alex")), "events[0]"),
            (
                "a later marriage of the household's",
                _household(_marry("pat", "alex", 2031), marriages=[{**PAIR, "year": 2030}]),
                "events[0]",
            ),
            (
                "two of the household's",
                _household(marriages=[PAIR, {"spouses": ["pat", "sam"], "year": 2030}]),
                "relationships.marriages[1]",
            ),
        ):
            with self.subTest(name):
                self.assertEqual(_findings(data), [("error", "married_twice", path)])

    def test_the_two_do_not_marry_again(self):
        found = _findings(_household(_marry("alex", "sam"), marriages=[PAIR]))
        self.assertEqual(found, [("error", "married_twice", "events[0]")])

    def test_two_with_a_spouse_each_are_one_finding(self):
        """Alex is married to Sam and Pat to Kim: the one wedding of Alex and Pat names both. When only one of the spouses
        may have died by then it is an error all the same."""
        for mortality, level, code in (
            ({}, "error", "married_twice"),
            ({"sam": {"mortality": "stochastic"}}, "error", "married_twice"),
            ({who: {"mortality": "stochastic"} for who in ("sam", "kim")}, "warning", "marriage_while_married"),
        ):
            data = _household(_marry("alex", "pat"), marriages=[PAIR, {"spouses": ["pat", "kim"]}], people=mortality)
            data["people"].append({**copy.deepcopy(data["people"][2]), "id": "kim", "name": "Kim"})
            data["people"][3] |= mortality.get("kim", {})
            data["people"][3]["accounts"][0]["id"] = "bank_kim"
            with self.subTest(mortality):
                self.assertEqual(_findings(data), [(level, code, "events[0]")])
                (message,) = [f.message for f in validate_spec(data, config=fixture_config()) if f.code == code]
                self.assertIn("'alex' is already married (to 'sam', at relationships.marriages[0])", message)
                self.assertIn("'pat' is already married (to 'kim', at relationships.marriages[1])", message)

    def test_a_widowed_person_marries_again(self):
        fixed = {"sam": {"age": 40, "birth": "1985-02", "mortality": "fixed_age", "death_age": 42}}
        for name, data in (
            ("a die event", _household(_marry("alex", "pat"), marriages=[PAIR], events=[_die("sam", "2027-04")])),
            ("the same month", _household(_marry("alex", "pat"), marriages=[PAIR], events=[_die("sam", "2028-06")])),
            ("a fixed age", _household(_marry("alex", "pat"), marriages=[PAIR], people=fixed)),
            (
                "of the household's",
                _household(marriages=[PAIR, {"spouses": ["alex", "pat"], "year": 2029}], events=[_die("sam", 2028)]),
            ),
        ):
            with self.subTest(name), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.assertEqual(_findings(data), [])
                built = build_household(spec_of(data), config=fixture_config(), seed=1)
                built.model.checks = "strict"
                built.model.run()
                self.assertIs(built.people["alex"].spouse, built.people["pat"])

    def test_one_dated_before_the_death_is_refused(self):
        data = _household(_marry("alex", "pat"), marriages=[PAIR], events=[_die("sam", "2028-07")])
        self.assertEqual(_findings(data), [("error", "married_twice", "events[0]")])

    def test_a_wedding_with_somebody_who_has_died(self):
        data = _household(_marry("alex", "sam"), events=[_die("sam", "2028-02")])
        self.assertEqual(_findings(data), [("warning", "marriage_after_death", "events[0]")])

    def test_one_after_the_run_is_not_checked(self):
        self.assertEqual(_findings(_household(_marry("pat", "sam", 2040), marriages=[PAIR])), [])

    def test_a_second_marriage_that_waits_for_a_death(self):
        """With stochastic mortality the first spouse is alive in some runs, where the wedding does not take place."""
        people = {"sam": {"mortality": "stochastic"}}
        data = _household(_marry("alex", "pat"), marriages=[PAIR], people=people)
        self.assertEqual(_findings(data), [("warning", "marriage_while_married", "events[0]")])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(spec_of(data), config=fixture_config(), seed=1)
            built.model.run()
        alex, sam, pat = (built.people[name] for name in ("alex", "sam", "pat"))
        self.assertFalse(sam.is_deceased)
        self.assertEqual((alex.spouse, sam.spouse, pat.spouse), (sam, alex, None))
        skipped = [event.message for event in built.model.event_log.list if "skipped" in event.message]
        self.assertEqual(skipped, ["marriage of Alex and Pat skipped: Alex is married to Sam"])


if __name__ == "__main__":
    unittest.main()
