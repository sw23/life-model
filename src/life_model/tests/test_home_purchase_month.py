# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The month a home was bought (``housing[].purchase_year`` as ``YYYY-MM``) is what the rules that count months from the
purchase read. A year alone is read as its January."""

import unittest
import warnings

import yaml

from ..api import build
from ..housing.home import Home, HomeExpenses
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import HouseholdSpec, build_model, dumps, loads, spec_from_model, validate_spec
from .spec_helpers import fixture_config, minimal
from .test_ca_housing import home as canadian_home
from .test_ca_housing import household as canadian_household
from .test_ca_housing import line_of, sale


def _home(bought=None, **fields) -> dict:
    """A home bought for 400,000 that is worth 700,000."""
    home = {"kind": "home", "id": "house", "purchase_price": 400_000, "current_value": 700_000, "value_growth_pct": 0}
    return home | {"expenses": {}} | ({} if bought is None else {"purchase_year": bought}) | fields


def _spec(bought=None, sold=None, *, end=2026, start=None, **fields) -> dict:
    data = minimal(jobs=[], housing=[_home(bought, **fields)])
    data["people"][0]["accounts"] = [{"kind": "bank", "balance": 400_000, "interest_pct": 0}]
    data["meta"]["end_year"] = end
    if start is not None:
        data["meta"]["start"] = start
    if sold is not None:
        at = {"year": sold[0], "month": sold[1]}
        data["events"] = [
            {"action": "sell_home", "person": "alex", "home": "house", "at": at, "selling_cost_pct": 0},
        ]
    return data


def _run(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build(data, seed=1, checks="strict")
        model.run()
    return model


def _taxed(data) -> float:
    """The taxable gain of the sale."""
    (sold,) = _run(data).event_log.of_kind("home_sold")
    return round(sold.details["taxable_gain"], 2)


class TestTheUSExclusion(unittest.TestCase):
    """IRC §121(a): owned and used as the main home for periods of two years or more of the five before the sale."""

    def test_eighteen_months_are_not_two_years(self):
        self.assertEqual(_taxed(_spec("2024-11", (2026, 5))), 300_000)

    def test_a_year_alone_counts_from_january(self):
        # 28 months from January 2024: 300,000 less the 250,000 of a single person.
        self.assertEqual(_taxed(_spec(2024, (2026, 5))), 50_000)
        self.assertEqual(_taxed(_spec("2024-01", (2026, 5))), 50_000)

    def test_an_unknown_date_passes(self):
        self.assertEqual(_taxed(_spec(None, (2026, 5))), 50_000)

    def test_two_years_to_the_month(self):
        self.assertEqual(_taxed(_spec("2024-05", (2026, 5))), 50_000)
        self.assertEqual(_taxed(_spec("2024-06", (2026, 5))), 300_000)

    def test_a_gain_within_a_year_is_short_term(self):
        # IRC §1222: held for more than a year. The home was bought in November 2025, and one bought in January that year was held for 16 months.
        gains = []
        for bought in ("2025-11", 2025):
            (filed,) = _run(_spec(bought, (2026, 5))).tax_returns.values()
            gains.append(filed.federal_tax)
        self.assertGreater(gains[0], gains[1])


class TestTheYearOfPurchase(unittest.TestCase):
    def test_a_home_on_the_return_only_since_its_month(self):
        """The months of a home on the return of the year it was bought in (IRC §163(h)(4)(A): the homes of the year)."""
        from ..countries.us.person_rules import _months_held

        for bought, months in (("2026-04", range(4, 13)), (2026, range(1, 13)), ("2025-04", range(1, 13))):
            with self.subTest(bought=bought):
                data = HouseholdSpec.model_validate(_spec(bought, start="2026-06"))
                model = build_model(data, config=fixture_config(), check=False)
                person = next(iter(model.household.people.values()))
                held = _months_held([person], [(person, home) for home in person.homes])
                self.assertEqual(list(held.values()), [set(months)])


class TestCanada(unittest.TestCase):
    """A home sold within twelve months of its purchase has no exemption (Income Tax Act, s. 12(12) to (14))."""

    def test_a_flipped_home(self):
        for bought, income in (("2025-06", 200_000), ("2025-04", 0), (2025, 0)):
            with self.subTest(bought=bought):
                house = canadian_home("house", 300_000, current_value=500_000, purchase_year=bought)
                spec = canadian_household([house], [sale("house", 2026, 4)])
                self.assertEqual(line_of(spec, 2026, "T1:13000"), [income])


class TestTheSpec(unittest.TestCase):
    def codes(self, data, level="error"):
        return {(one.path, one.code) for one in validate_spec(HouseholdSpec.model_validate(data)) if one.level == level}

    def test_the_two_spellings(self):
        for text in ("2024", "2024-11"):
            data = yaml.safe_load(f"purchase_year: {text}")
            spec = loads(yaml.safe_dump(_spec(data["purchase_year"])))
            self.assertEqual(spec.people[0].housing[0].purchase_year, data["purchase_year"])
            self.assertEqual(loads(dumps(spec)), spec)

    def test_a_month_that_is_none(self):
        for bad in ("2024-13", "2024-1", "November 2024"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                HouseholdSpec.model_validate(_spec(bad))

    def test_a_home_owned_at_the_start_was_not_bought_after_it(self):
        found = ("people[0].housing[0].purchase_year", "purchase_after_start")
        for bought, refused in (("2026-06", False), (2026, False), ("2026-07", True), (2027, True), ("2027-01", True)):
            with self.subTest(bought=bought):
                self.assertEqual(found in self.codes(_spec(bought, start="2026-06")), refused)

    def test_the_month_is_written_back(self):
        """A household saved during a run and run on is taxed like the run that was not interrupted."""
        buys = {"action": "buy_home", "person": "alex", "at": {"year": 2026, "month": 11}, "down_payment": 100_000}
        buys["home"] = _home(current_value=100_000, purchase_price=100_000, id="flat", value_growth_pct=5)
        data = _spec("2024-11", end=2028)
        data["events"] = [buys]
        model = build_model(HouseholdSpec.model_validate(data), config=fixture_config(), seed=1, check=False)
        for _ in range(12):
            model.step()
        saved = spec_from_model(model)
        self.assertEqual([home.purchase_year for home in saved.people[0].housing], ["2024-11", "2026-11"])
        again = build_model(loads(dumps(saved)), config=fixture_config(), seed=1, check=False)
        homes = next(iter(again.household.people.values())).homes_in_order
        self.assertEqual([home.purchase_period for home in homes], [(2024, 11), (2026, 11)])

    def test_january_is_written_as_the_year(self):
        model = build_model(HouseholdSpec.model_validate(_spec("2024-01")), config=fixture_config(), check=False)
        self.assertEqual(spec_from_model(model).people[0].housing[0].purchase_year, 2024)


class TestTheConstructor(unittest.TestCase):
    def test_a_year_or_a_month(self):
        model = LifeModel(start_year=2026, end_year=2027, config=fixture_config())
        person = Person(Family(model), "Alex", age=40, retirement_age=65, spending=Spending(model, base_annual=0))
        for given, period in ((2024, (2024, 1)), ("2024", (2024, 1)), ("2024-11", (2024, 11)), (None, None)):
            with self.subTest(given=given):
                home = Home(person, "Home", 100_000, expenses=HomeExpenses(model), purchase_year=given)
                self.assertEqual(home.purchase_period, period)
        with self.assertRaises(ValueError):
            Home(person, "Home", 100_000, expenses=HomeExpenses(model), purchase_year="2024-13")


if __name__ == "__main__":
    unittest.main()
