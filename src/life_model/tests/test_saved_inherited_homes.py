# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A home that somebody who died left its owner (``housing[].inherited_from``): a gain on it is long-term however soon it is
sold (IRC §1223(9)), also in a household saved during a run and run on."""

import unittest
import warnings

from ..housing.home import Home, HomeExpenses
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model, validate_spec
from .spec_helpers import fixture_config, minimal


def _home(**fields) -> dict:
    return {"kind": "home", "id": "house", "purchase_price": 100_000, "value_growth_pct": 0, "expenses": {}, **fields}


def _person(name, birth, *housing) -> dict:
    return {
        "id": name.lower(),
        "name": name,
        "age": 2026 - birth,
        "birth": f"{birth}-01",
        "retirement_age": 65,
        "spending": {"amount_annual": 0, "growth_pct": 0},
        "accounts": [{"kind": "bank", "balance": 500_000, "interest_pct": 0}],
        "housing": list(housing),
    }


def _event(action, person, when, **fields) -> dict:
    return {"action": action, "person": person, "at": dict(zip(("year", "month"), when, strict=True)), **fields}


def _sell(home, when) -> dict:
    return _event("sell_home", "kim", when, home=home, selling_cost_pct=0)


def _household(people, events, *, married=False, end=2027) -> dict:
    data = {"meta": {"name": "h", "start_year": 2026, "end_year": end}, "people": people, "events": events}
    if married:
        data["relationships"] = {"marriages": [{"spouses": [person["id"] for person in people]}]}
    return data


def _heir(death, sold) -> dict:
    """Alex's home passes to Kim, who sells it with a gain of 120,000."""
    alex = _person("Alex", 1946, _home(current_value=400_000, value_growth_pct=30, purchase_year=2000))
    return _household([alex, _person("Kim", 1976)], [_event("die", "alex", death), _sell("house", sold)])


def _survivor() -> dict:
    """Alex buys a home of their own two months before they die, and Kim sells it with a gain of 90,000."""
    bought = _home(purchase_price=300_000, value_growth_pct=30, joint=False)
    events = [
        _event("buy_home", "alex", (2026, 4), down_payment=300_000, home=bought),
        _event("die", "alex", (2026, 6)),
        _sell("house", (2027, 3)),
    ]
    return _household([_person("Alex", 1966), _person("Kim", 1976)], events, married=True)


class _Runs(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def built(self, spec):
        model = build_model(spec, config=fixture_config(), seed=1)
        model.checks = "strict"
        return model

    def run_on(self, data, months=0):
        """The model of ``data`` after its run, saved and read again after ``months``."""
        model = self.built(HouseholdSpec.model_validate(data))
        if months:
            for _ in range(months):
                model.step()
            self.saved = spec_from_model(model)
            model = self.built(loads(dumps(self.saved)))
        model.run()
        return model

    def tax(self, model, year) -> float:
        return round(sum(filed.federal_tax for filed in model.tax_returns.values() if filed.year == year), 2)

    def saved_home(self, home="house") -> dict:
        """What the saved household says of the home."""
        (found,) = [one for person in self.saved.people for one in person.housing if one.id == home]
        return found.model_dump(exclude_none=True)


class TestSavedAndRunOn(_Runs):
    def test_the_tax_is_that_of_the_run_that_went_on(self):
        for name, data, months, bought, whose in (
            ("heir, 2026-11", _heir((2026, 11), (2027, 6)), (6, 11, 12, 15, 17), "2026-11", "other"),
            ("heir, 2026-06", _heir((2026, 6), (2027, 3)), (3, 6, 9, 12, 14), "2026-06", "other"),
            ("surviving spouse", _survivor(), (2, 4, 6, 9, 12, 14), "2026-04", "late_spouse"),
        ):
            expected = self.tax(self.run_on(data), 2027)
            self.assertGreater(expected, 0)
            for month in months:
                with self.subTest(name=name, month=month):
                    self.assertEqual(self.tax(self.run_on(data, month), 2027), expected)
            found = self.saved_home()
            self.assertEqual((found["purchase_year"], found["inherited_from"]), (bought, whose))

    def test_a_home_of_the_late_spouse_still_takes_the_place_of_the_main_one(self):
        """Kim got Alex's flat, bought in April 2026, and sells the couple's house in March 2027: the flat was bought within
        the year before, so it is the main home since April 2026, two years before it is sold (IRC §121(a))."""
        flat = _home(id="flat", value_growth_pct=10, joint=False)
        people = [_person("Kim", 1976, _home(purchase_year=2010)), _person("Alex", 1966)]
        events = [
            _event("buy_home", "alex", (2026, 4), down_payment=100_000, home=flat),
            _event("die", "alex", (2026, 6)),
            _sell("house", (2027, 3)),
            _sell("flat", (2028, 5)),
        ]
        data = _household(people, events, married=True, end=2028)
        for months in (0, 6, 12, 14):
            with self.subTest(months=months):
                model = self.run_on(data, months)
                (_, sold) = model.event_log.of_kind("home_sold")
                self.assertEqual(round(sold.details["taxable_gain"], 2), 0)

    def test_an_inherited_home_takes_no_place(self):
        """Kim inherits Alex's house in June 2026 and sells their own home in March 2027: the house is the main one from then
        on, not since the death, and was so for fourteen months at its sale."""
        alex = _person("Alex", 1946, _home(value_growth_pct=10, purchase_year=2000))
        kim = _person("Kim", 1976, _home(id="flat", purchase_year=2010))
        events = [_event("die", "alex", (2026, 6)), _sell("flat", (2027, 3)), _sell("house", (2028, 5))]
        data = _household([alex, kim], events, end=2028)
        gains = []
        for months in (0, 6, 12, 14):
            (_, sold) = self.run_on(data, months).event_log.of_kind("home_sold")
            gains.append(round(sold.details["taxable_gain"], 2))
        self.assertGreater(gains[0], 0)
        self.assertEqual(gains, gains[:1] * 4)

    def test_a_home_the_late_spouse_had_inherited(self):
        """It passed to Alex in 2025 and to Kim in 2026, and is still one that nobody bought."""
        home = _home(joint=False, purchase_year="2025-12", inherited_from="other")
        people = [_person("Alex", 1966, home), _person("Kim", 1976)]
        self.run_on(_household(people, [_event("die", "alex", (2026, 6))], married=True), 8)
        self.assertEqual(self.saved_home()["inherited_from"], "other")

    def test_a_joint_home_keeps_the_date_it_was_bought(self):
        """Half of it was the survivor's own before the death, so it says nothing."""
        people = [_person("Alex", 1966, _home(purchase_year=2020)), _person("Kim", 1976)]
        self.run_on(_household(people, [_event("die", "alex", (2026, 6))], married=True), 8)
        self.assertNotIn("inherited_from", self.saved_home())


class TestTheSpec(_Runs):
    def _owner(self, **fields) -> dict:
        """Alex sells a home with a gain of 200,000 in March 2026."""
        data = minimal(jobs=[], housing=[_home(current_value=300_000, **fields)])
        data["people"][0]["accounts"] = [{"kind": "bank", "balance": 1_000, "interest_pct": 0}]
        data["events"] = [{**_sell("house", (2026, 3)), "person": "alex"}]
        return data

    def test_a_home_inherited_before_the_run(self):
        """A gain of 200,000 and nothing else: taxed at the long-term rates (IRC §1(h)), which are lower."""
        taxes = {
            whose: self.tax(self.run_on(self._owner(purchase_year="2025-10", inherited_from=whose)), 2026)
            for whose in (None, "other", "late_spouse")
        }
        self.assertEqual(taxes["other"], taxes["late_spouse"])
        self.assertLess(taxes["other"], taxes[None])

    def test_it_is_written_only_when_set(self):
        for whose in (None, "other", "late_spouse"):
            with self.subTest(whose=whose):
                spec = HouseholdSpec.model_validate(self._owner(inherited_from=whose))
                self.assertEqual("inherited_from" in dumps(spec), whose is not None)
                self.assertEqual(loads(dumps(spec)), spec)

    def test_a_home_that_an_event_buys_is_not_inherited(self):
        data = minimal(jobs=[])
        data["events"] = [_event("buy_home", "alex", (2026, 4), home=_home(inherited_from="other"))]
        found = {one.path: one for one in validate_spec(HouseholdSpec.model_validate(data)) if one.level == "error"}
        self.assertEqual(found["events[0].home.inherited_from"].code, "bought_and_inherited")


class TestTheConstructor(unittest.TestCase):
    def test_who_left_it(self):
        model = LifeModel(start_year=2026, end_year=2027, config=fixture_config())
        person = Person(Family(model), "Alex", age=40, retirement_age=65, spending=Spending(model, base_annual=0))
        for whose, long_term, replaces in ((None, False, True), ("late_spouse", True, True), ("other", True, False)):
            with self.subTest(whose=whose):
                home = Home(
                    person,
                    "Home",
                    100_000,
                    expenses=HomeExpenses(model),
                    purchase_year="2025-10",
                    inherited_from=whose,
                )
                self.assertEqual((home.held_over_a_year, home.bought_within(12)), (long_term, replaces))
        with self.assertRaises(ValueError):
            Home(person, "Home", 100_000, expenses=HomeExpenses(model), inherited_from="aunt")


if __name__ == "__main__":
    unittest.main()
