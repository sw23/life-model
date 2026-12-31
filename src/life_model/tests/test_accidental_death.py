# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A dated death that was an accident (the ``die`` event's ``accidental``), and Social Security's nine months of marriage for a
widow(er)'s benefit, which are "deemed to be satisfied, where such individual dies within the applicable nine-month period,
if his death is accidental" (42 U.S.C. 416(k)(1)(A)).

The people are those of :mod:`.test_widow_marriage_length`: Alex's primary insurance amount is 3,000 and Blake's 500."""

import unittest

from life_model.account.bank import BankAccount
from life_model.invariants import check_model
from life_model.model import LifeModel
from life_model.people.family import Family
from life_model.people.person import MortalityMode, Person, Spending
from life_model.spec import HouseholdSpec, build_model
from life_model.spec.extract import spec_from_model
from life_model.spec.io import dumps, loads
from life_model.tests.test_social_security_marriage import FRA_1957, _built, _checks, _spec
from life_model.tests.test_survivor_benefits import _person
from life_model.tests.test_widow_marriage_length import _dies, _marries


def _accident(person, year, month, accidental=True):
    return {**_dies(person, year, month), "accidental": accidental}


class TestTheNineMonths(unittest.TestCase):
    def after(self, death, *, wedding=(2026, 3), blakes_entry=True, **alex):
        """What Blake, who marries Alex in March 2026, is paid in January 2028."""
        a, b = _person("a", "1957-03", FRA_1957, pia=3000), _person("b", "1957-03", FRA_1957, pia=500)
        a.update(alex)
        if not blakes_entry:
            del b["public_pensions"]
        self.model = _built([a, b], 2028, _marries("b", "a", *wedding), death, marriages=())
        self.model.checks = "strict"
        checks = _checks(self.model.run())
        self.assertEqual(check_model(self.model), [])
        return checks.get(("b", 2028, 1), 0)

    def test_are_not_asked_after_an_accident(self):
        self.assertEqual(self.after(_accident("a", 2026, 6)), 3000)
        self.assertFalse(any("less than nine months" in str(e.message) for e in self.model.event_log.list))

    def test_are_asked_after_any_other_death(self):
        self.assertEqual(self.after(_dies("a", 2026, 6)), 500)
        self.assertEqual(self.after(_accident("a", 2026, 6, accidental=False)), 500)

    def test_a_survivor_without_an_entry(self):
        self.assertEqual(self.after(_accident("a", 2026, 6), blakes_entry=False), 3000)

    def test_benefits_overpaid_are_withheld_from_the_survivor(self):
        # The widow(er)'s benefit that the accident leaves takes the repayment, not the estate.
        terms = {"birth": "1963-07", "age": 62, "jobs": [{"company": "Company", "salary_annual": 120_000}]}
        terms["public_pensions"] = [
            {
                "program": "social_security",
                "claim_age": 63,
                "fra_from_birth_year": True,
                "pia_override_monthly": 3000,
                "earnings_test": True,
            }
        ]
        repaid = []
        for death in (_dies("a", 2027, 6), _accident("a", 2027, 6)):
            self.after(death, wedding=(2027, 1), blakes_entry=False, **terms)
            kinds = [entry for entry in self.model.ledger.entries if entry.kind == "benefit_repaid"]
            repaid.append(sum(entry.amount for entry in kinds))
        self.assertGreater(repaid[0], 10_000)
        self.assertEqual(repaid[1], 0)


class TestTheSpec(unittest.TestCase):
    def spec(self, *events) -> HouseholdSpec:
        people = [_person(pid, "1957-03", FRA_1957, pia=1000) for pid in ("a", "b")]
        data = _spec(people, 2028, marriages=[{"spouses": ["a", "b"]}])
        return HouseholdSpec.model_validate({**data, "events": list(events)})

    def deaths(self, spec):
        return [event for event in spec.events if event.action == "die"]

    def test_is_written_only_when_given(self):
        self.assertNotIn("accidental", self.spec(_dies("a", 2027, 6)).model_dump_json())
        spec = self.spec(_accident("a", 2027, 6))
        self.assertEqual(loads(dumps(spec)), spec)
        self.assertIs(self.deaths(loads(dumps(spec)))[0].accidental, True)

    def test_a_household_saved_before_or_during_the_run_keeps_it(self):
        # March is Alex's birth month: a death in it is one at an age.
        for month in (3, 6):
            for steps in (0, 5):
                with self.subTest(month=month, steps=steps):
                    model = build_model(self.spec(_accident("a", 2027, month)), check=False)
                    for _ in range(steps):
                        model.step()
                    saved = spec_from_model(model)
                    (death,) = self.deaths(saved)
                    self.assertEqual((death.at.year, death.at.month, death.accidental), (2027, month, True))
                    again = build_model(saved, check=False)
                    again.run()
                    (late,) = again.deceased_people
                    self.assertEqual((late.death_period, late.accidental_death), ((2027, month), True))

    def test_a_saved_household_without_it(self):
        model = build_model(self.spec(_dies("a", 2027, 6)), check=False)
        model.step()
        self.assertNotIn("accidental", spec_from_model(model).model_dump_json())


class TestTheEngine(unittest.TestCase):
    def person(self, **terms) -> Person:
        model = LifeModel(start_year=2026, end_year=2026, seed=1)
        person = Person(Family(model), "Alex", 60, 65, Spending(model, 0), **terms)
        BankAccount(person, company="Bank", balance=10_000)
        return person

    def test_the_death_call(self):
        for given, accidental in (({}, False), ({"accidental": True}, True)):
            person = self.person()
            person.die(**given)
            self.assertIs(person.accidental_death, accidental)

    def test_a_drawn_death_is_never_an_accident(self):
        person = self.person(mortality_mode=MortalityMode.STOCHASTIC)
        person.accidental_death = True
        person.annual_mortality_chance = lambda: 1.0
        person.model.step()
        self.assertTrue(person.is_deceased)
        self.assertFalse(person.accidental_death)


if __name__ == "__main__":
    unittest.main()
