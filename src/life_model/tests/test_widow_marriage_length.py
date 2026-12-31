# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How long a marriage must have lasted for Social Security, and what makes the time unnecessary.

* A widow(er) has been married to the worker "for a period of not less than nine months immediately prior to the day on
  which he died" (42 U.S.C. 416(c)(1)(E), (g)(1)(E); 20 CFR 404.335(a)(1)), or is the parent of the worker's child (clause
  (A); 404.335(a)(3)), or could have had a widow(er)'s benefit in the month before the wedding (clause (F); 404.335(a)(4)).
* A spouse has been married for a year, or is the parent of the worker's child, whenever it was born (416(b)(1)-(2), (f);
  404.330(a)).

Alex, Blake and Casey are born in March 1957 and claim at full retirement age, September 2023, primary insurance amounts of
3,000, 500 and 2,000."""

import unittest

from life_model import api
from life_model.people.person import Person
from life_model.spec import HouseholdSpec, build_model
from life_model.spec.extract import spec_from_model
from life_model.tests.test_social_security_marriage import FRA_1957, _built, _checks, _spec
from life_model.tests.test_survivor_benefits import _person


def _dies(person, year, month):
    return {"action": "die", "person": person, "at": {"year": year, "month": month}}


def _marries(person, spouse, year, month):
    return {"action": "marry", "person": person, "spouse": spouse, "at": {"year": year, "month": month}}


class _Case(unittest.TestCase):
    def people(self, *, blakes_entry=True, alexs_child=None, blakes_child=None, spousal=False):
        a = _person("a", "1957-03", FRA_1957, pia=3000)
        b = _person("b", "1957-03", FRA_1957, pia=500, spousal_benefit=spousal)
        if not blakes_entry:
            del b["public_pensions"]
        for person, child in ((a, alexs_child), (b, blakes_child)):
            if child is not None:
                free = {"cost_override_annual": 0, "college_cost_annual": 0}
                person["children"] = [{"name": "Kim", **free, **child}]
        return [a, b, _person("c", "1957-03", FRA_1957, pia=2000)]

    def checks(self, people, *events, end_year=2028, marriages=()):
        model = _built(people, end_year, *events, marriages=marriages)
        model.checks = "strict"
        self.model = model
        return _checks(model.run())


class TestNineMonths(_Case):
    def after(self, months, **people):
        """What Blake, who marries Alex in March 2026, is paid in 2028 when Alex dies ``months`` later."""
        year, month = divmod(2026 * 12 + 2 + months, 12)
        return self.checks(self.people(**people), _marries("b", "a", 2026, 3), _dies("a", year, month + 1)).get(
            ("b", 2028, 1), 0
        )

    def test_a_shorter_marriage_gives_no_benefit(self):
        self.assertEqual(self.after(8), 500)
        self.assertTrue(any("less than nine months" in str(e.message) for e in self.model.event_log.list))

    def test_nine_months(self):
        self.assertEqual(self.after(9), 3000)

    def test_somebody_without_an_entry(self):
        self.assertEqual(self.after(8, blakes_entry=False), 0)
        self.assertEqual(self.after(9, blakes_entry=False), 3000)

    def test_a_child_of_both(self):
        for name, child in (
            ("born before the wedding", {"birth_year": 2000, "other_parent": "b"}),
            ("born after it", {"birth_year": 2026, "birth_month": 5}),
        ):
            with self.subTest(name):
                self.assertEqual(self.after(4, alexs_child=child), 3000)

    def test_a_child_with_the_other_parent(self):
        self.assertEqual(self.after(4, blakes_child={"birth_year": 2000, "other_parent": "a"}), 3000)

    def test_a_child_of_one_of_them(self):
        for name, child in (
            ("nobody is said to be the other parent", {"birth_year": 2000}),
            ("somebody else is", {"birth_year": 2026, "birth_month": 5, "other_parent": "c"}),
        ):
            with self.subTest(name):
                self.assertEqual(self.after(4, alexs_child=child), 500)

    def test_a_marriage_from_before_the_run(self):
        # Without a date it is taken as a long one; one of October 2025 is eight months old in June 2026.
        for marriage, paid in (({}, 3000), ({"year": 2025, "month": 10}, 500), ({"year": 2025, "month": 9}, 3000)):
            with self.subTest(marriage):
                marriages = [{"spouses": ["a", "b"], **marriage}]
                checks = self.checks(self.people(), _dies("a", 2026, 6), end_year=2027, marriages=marriages)
                self.assertEqual(checks["b", 2027, 1], paid)

    def test_a_widow_who_remarries(self):
        # Blake has 3,000 as Alex's widow(er) in the month before the wedding, so Casey's death after two months counts too:
        # nothing is refused.
        self.checks(
            self.people(),
            _marries("b", "a", 2026, 1),
            _dies("a", 2026, 10),
            _marries("b", "c", 2027, 2),
            _dies("c", 2027, 4),
        )
        self.assertFalse(any("less than nine months" in str(e.message) for e in self.model.event_log.list))


class TestTheSpouseOfAWorker(_Case):
    def test_a_child_from_before_the_wedding_waives_the_year(self):
        # Half of 3,000 is 1,000 over the own 500, from the month after the wedding.
        wedding = _marries("b", "a", 2026, 3)
        for child, first in (({"birth_year": 2000, "other_parent": "b"}, 4), ({"birth_year": 2000}, None)):
            with self.subTest(child):
                checks = self.checks(self.people(spousal=True, alexs_child=child), wedding, end_year=2026)
                months = [m for m in range(1, 13) if checks["b", 2026, m] == 1500]
                self.assertEqual(months, [] if first is None else list(range(first, 13)))


class TestTheSpec(_Case):
    def spec(self, **child):
        people = self.people(alexs_child={"birth_year": 2000, **child})
        return _spec(people, 2026, marriages=[{"spouses": ["a", "b"]}])

    def saved(self, **child):
        return spec_from_model(build_model(HouseholdSpec.model_validate(self.spec(**child))))

    def test_the_other_parent_is_saved(self):
        model = build_model(self.saved(other_parent="b"))
        (kim,) = [child for person in model.agents_by_type[Person] for child in person.children]
        self.assertEqual({parent.name for parent in kim.parents}, {"Alex", "Blake"})

    def test_a_child_without_one_has_no_such_field(self):
        self.assertNotIn("other_parent", self.saved().model_dump_json())

    def test_it_is_somebody_else_of_the_household(self):
        for other, code in (("a", "same_person"), ("nobody", "unknown_reference")):
            with self.subTest(other):
                found = [f for f in api.validate(self.spec(other_parent=other)) if f.level == "error"]
                self.assertEqual([f.code for f in found], [code])


if __name__ == "__main__":
    unittest.main()
