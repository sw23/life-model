# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating the fields of a home, of its purchase and of what was sold before the run (:mod:`life_model.spec.migrate`).

A file with ``spec_version: 2`` can have some of them under an earlier name, as households saved by the web app do: the same moves
are made there."""

import copy
import json
import unittest
from pathlib import Path

import yaml

from ..spec import HouseholdSpec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .spec_helpers import minimal

EARLY = """\
# A synthetic household.
spec_version: 2
meta: {name: early, start_year: 2026, end_year: 2028}
people:
  - id: pat
    name: Pat
    age: 40
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts:
      - {kind: bank, balance: 100}
      - kind: tfsa
        country: CA
        canada:
          # They sold it in the spring.
          last_lived_in_own_home: 2024  # the flat
      - kind: rrsp
        country: CA
        canada:
          hbp_first_withdrawal: 2024
          hbp_balance: 1000
          last_lived_in_own_home: 2022
    housing:
      - kind: home
        id: house
        purchase_price: 300000
        purchase_year: 2025  # the deed
        canada: {municipality: Toronto}
        expenses: {}
      - {kind: home, id: shed, purchase_price: 1000, expenses: {}}
canada:
  # From the deeds.
  home_purchases:
    - {home: house, month: 2025-11}
    - {home: shed, month: 2025-06}
events:
  - action: buy_home
    person: pat
    at: {year: 2026, month: 3}
    home:
      kind: home
      id: condo
      purchase_price: 500000
      expenses: {}
      canada:
        municipality: Toronto  # Queen Street
    cash_funding:
      closing_costs: 0
      cash_floor: 0
      minimum_down_payment: 0
      mortgage_limit: 500000
      rate_pct: 4
      term_years: 25
      down_payment_fraction: 0.35  # keep the rest
  - {action: prepay_mortgage, person: pat, home: condo, at: {year: 2026, month: 12, day: 31}, cash_fraction: 0.5}
"""

MOVED = """\
# A synthetic household.
spec_version: 2
meta: {name: early, start_year: 2026, end_year: 2028}
people:
  - id: pat
    name: Pat
    age: 40
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts:
      - {kind: bank, balance: 100}
      - kind: tfsa
        country: CA
      - kind: rrsp
        country: CA
        canada:
          hbp_first_withdrawal: 2024
          hbp_balance: 1000
    housing:
      - kind: home
        id: house
        purchase_price: 300000
        purchase_year: 2025-11  # the deed
        expenses: {}
        municipality: Toronto
      - {kind: home, id: shed, purchase_price: 1000, expenses: {}, purchase_year: 2025-06}
    last_lived_in_own_home: 2024
events:
  - action: buy_home
    person: pat
    at: {year: 2026, month: 3}
    home:
      kind: home
      id: condo
      purchase_price: 500000
      expenses: {}
      municipality: Toronto
    cash_funding:
      closing_costs: 0
      cash_floor: 0
      minimum_down_payment: 0
      mortgage_limit: 500000
      rate_pct: 4
      term_years: 25
      cash_pct: 35  # keep the rest
  - {action: prepay_mortgage, person: pat, home: condo, at: {year: 2026, month: 12, day: 31}, cash_pct: 50}
"""


def _purchase(**event) -> dict:
    """A household that buys a home, and the event."""
    data = minimal(jobs=[])
    home = {"kind": "home", "id": "home", "purchase_price": 100_000, "expenses": {}}
    data["events"] = [{"action": "buy_home", "person": "alex", "at": {"year": 2026}, "home": home, **event}]
    return data


class TestAnEarlierSpellingOfFormat2(unittest.TestCase):
    maxDiff = None

    def test_every_field_has_its_place(self):
        found, changes = migrate_data(yaml.safe_load(EARLY))
        self.assertEqual(found, yaml.safe_load(MOVED))
        HouseholdSpec.model_validate(found)
        self.assertIsNone(outdated(found))
        self.assertEqual(migrate_data(found), (found, []))
        said = {change.old: change.new for change in changes}
        self.assertEqual(
            said,
            {
                "people[0].housing[0].canada.municipality": "people[0].housing[0].municipality",
                "canada.home_purchases[0] (home: house)": "people[0].housing[0].purchase_year (2025-11)",
                "canada.home_purchases[1] (home: shed)": "people[0].housing[1].purchase_year (2025-06)",
                "people[0].accounts[1].canada.last_lived_in_own_home": "people[0].last_lived_in_own_home",
                "people[0].accounts[2].canada.last_lived_in_own_home": "dropped: people[0].accounts[1] gives a later year",
                "events[0].home.canada.municipality": "events[0].home.municipality",
                "events[0].cash_funding.down_payment_fraction": "events[0].cash_funding.cash_pct (35)",
                "events[1].cash_fraction": "events[1].cash_pct (50)",
            },
        )

    def test_the_text(self):
        moved = migrate_text(EARLY)
        self.assertEqual(yaml.safe_load(moved.text), yaml.safe_load(MOVED))
        self.assertTrue(moved.comments_kept)
        for comment in (
            "They sold it in the spring",
            "the flat",
            "the deed",
            "Queen Street",
            "keep the rest",
            "From the deeds",
        ):
            with self.subTest(comment=comment):
                self.assertIn(comment, moved.text)

    def test_json(self):
        self.assertEqual(json.loads(migrate_text(json.dumps(yaml.safe_load(EARLY))).text), yaml.safe_load(MOVED))

    def test_a_field_under_its_old_name_says_where_it_went(self):
        for data, where in (
            (_purchase(cash_funding={"down_payment_fraction": 1}), "events[0].cash_funding.cash_pct (100)"),
            ({**minimal(), "canada": {"home_purchases": []}}, "canada.home_purchases"),
        ):
            with self.subTest(where=where):
                self.assertIn(where, outdated(data))

    def test_the_guide_has_them(self):
        guide = Path(__file__).resolve().parents[3] / "docs" / "migrating-specs.md"
        if not guide.is_file():
            self.skipTest("the docs are not installed")
        text = guide.read_text(encoding="utf-8")
        for name in (
            "home_purchases",
            "last_lived_in_own_home",
            "municipality",
            "down_payment_fraction",
            "cash_fraction",
        ):
            self.assertIn(name, text)

    def test_beside_other_fields_of_the_household(self):
        data = yaml.safe_load(EARLY)
        data["canada"]["designated_years"] = [{"person": "pat", "years": [2020]}]
        found, _ = migrate_data(data)
        (person,) = found["people"]
        self.assertEqual(person["tax_history"], {"canada": {"designated_years": [2020]}})
        self.assertEqual(person["last_lived_in_own_home"], 2024)
        text = EARLY.replace(
            "canada:\n  # From", "canada:\n  designated_years: [{person: pat, years: [2020]}]\n  # From"
        )
        moved = migrate_text(text)
        self.assertEqual((yaml.safe_load(moved.text), moved.comments_kept), (found, True))

    def test_unset_fields_are_dropped(self):
        data = yaml.safe_load(EARLY)
        for account in data["people"][0]["accounts"][1:]:
            account["canada"]["last_lived_in_own_home"] = None
        data["people"][0]["housing"][0]["canada"] = {}
        data["canada"] = {"home_purchases": None}
        data["events"][0]["home"]["canada"] = {"municipality": None}
        found, _ = migrate_data(data)
        self.assertNotIn("canada", found)
        self.assertNotIn("canada", found["events"][0])
        self.assertEqual([account.get("canada") for account in found["people"][0]["accounts"][:2]], [None, None])
        HouseholdSpec.model_validate(found)

    def test_a_month_for_a_home_that_is_not_there(self):
        found, changes = migrate_data(
            {**minimal(), "spec_version": 2, "canada": {"home_purchases": [{"home": "shed", "month": "2025-06"}]}}
        )
        self.assertNotIn("canada", found)
        self.assertIn("dropped", changes[0].new)

    def test_the_purchases_own_municipality_stays(self):
        # It is the one the land transfer tax reads.
        data = _purchase(canada={"municipality": "Ottawa"})
        data["events"][0]["home"]["canada"] = {"municipality": "Toronto"}
        event = migrate_data(data)[0]["events"][0]
        self.assertEqual((event["home"]["municipality"], "canada" in event), ("Ottawa", False))


class TestFormat1(unittest.TestCase):
    def test_a_purchase_goes_straight_to_the_new_fields(self):
        data = _purchase(cash_funding={"closing_costs": 0, "down_payment_fraction": 0.07})
        data["spec_version"] = 1
        data["events"][0]["home"]["canada"] = {"municipality": "Toronto", "first_time_buyer": True}
        data["events"].append({"action": "prepay_mortgage", "home": "home", "cash_fraction": 0.333})
        found, _ = migrate_data(data)
        event, prepayment = found["events"]
        self.assertEqual((event["home"]["municipality"], event["first_time_buyer"]), ("Toronto", True))
        self.assertNotIn("canada", {**event, **event["home"]})
        self.assertEqual(event["cash_funding"], {"closing_costs": 0, "cash_pct": 7})
        self.assertEqual((prepayment["cash_pct"], "cash_fraction" in prepayment), (33.3, False))

    def test_a_home_bought_at_the_start(self):
        data = minimal(jobs=[])
        data["spec_version"] = 1
        home = {
            "kind": "home",
            "id": "h",
            "purchase_price": 1000,
            "expenses": {},
            "purchase": True,
            "down_payment": 1000,
        }
        data["people"][0]["housing"] = [{**home, "canada": {"municipality": "Toronto"}}]
        (event,) = migrate_data(data)[0]["events"]
        self.assertEqual(event["home"]["municipality"], "Toronto")
        self.assertNotIn("canada", {**event, **event["home"]})

    def test_a_purchase_year_stays(self):
        data = minimal(jobs=[], housing=[{"kind": "home", "purchase_price": 1, "expenses": {}, "purchase_year": 2020}])
        before = copy.deepcopy(data)
        self.assertEqual(migrate_data(data), ({**before}, []))

    def test_both_names_are_an_error(self):
        for holder in (
            {"cash_funding": {"down_payment_fraction": 0.5, "cash_pct": 50}},
            {"cash_fraction": 0.5, "cash_pct": 50},
        ):
            with self.subTest(holder=holder), self.assertRaisesRegex(MigrationError, "cash_pct is given.*keep one"):
                migrate_data(_purchase(**holder))

    def test_numbers_written_as_text(self):
        # YAML reads 5e-1 as text, and the schema takes a number in quotes.
        for share, percent in (("5e-1", 50), ("0.35", 35), ("1", 100)):
            with self.subTest(share=share):
                self.assertEqual(migrate_data(_purchase(cash_fraction=share))[0]["events"][0]["cash_pct"], percent)
        tfsa = {"kind": "tfsa", "country": "CA", "canada": {"last_lived_in_own_home": "2024"}}
        found, _ = migrate_data(minimal(accounts=[tfsa]))
        self.assertEqual(found["people"][0]["last_lived_in_own_home"], 2024)
        self.assertNotIn("tax_history", found["people"][0])

    def test_a_value_that_is_no_number_is_left_to_the_schema(self):
        for value in ("half", True, float("inf")):
            with self.subTest(value=value):
                self.assertIs(migrate_data(_purchase(cash_fraction=value))[0]["events"][0]["cash_pct"], value)


if __name__ == "__main__":
    unittest.main()
