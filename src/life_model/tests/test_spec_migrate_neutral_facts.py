# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The facts of a household that Canada's rules read, and any country has, left the ``canada`` blocks: every earlier place of each
migrates, to the same result, and none is read any more."""

import copy
import unittest

import yaml
from pydantic import ValidationError

from ..api import build
from ..spec import HouseholdSpec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .test_ca_housing import purchase
from .test_ca_payroll import employee


def _household(event: dict) -> dict:
    """Pat, who buys the home of ``event``."""
    spec = employee(jobs=[], spending={"amount_annual": 0, "growth_pct": 0})
    spec["people"][0]["accounts"][0]["balance"] = 250000
    return spec | {"spec_version": 2, "events": [event]}


def _paid(spec: dict) -> list[tuple]:
    """Every movement of money of a run of ``spec``."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    for _ in range(12):
        model.step()
    return [(entry.month, entry.kind, entry.amount, entry.sink) for entry in model.ledger.entries]


class TestTheFactsOfAPurchase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.new = _household(purchase(500000, 100000, municipality="Toronto", first_time_buyer=True))
        facts = {"municipality": "Toronto", "first_time_buyer": True}
        bare = _household(purchase(500000, 100000))
        on_the_event, on_the_home, split, first = (copy.deepcopy(bare) for _ in range(4))
        on_the_event["events"][0]["canada"] = facts
        on_the_home["events"][0]["home"]["canada"] = facts
        split["events"][0]["home"]["canada"] = {"municipality": "Toronto"}
        split["events"][0]["canada"] = {"first_time_buyer": True}
        first["events"][0]["home"]["canada"] = facts
        first["spec_version"] = 1
        self.old = {"event": on_the_event, "home": on_the_home, "both": split, "format 1": first}

    def test_every_earlier_place_goes_to_the_new_one(self):
        for name, data in self.old.items():
            with self.subTest(name):
                found, changes = migrate_data(data)
                self.assertEqual(found, self.new)
                gone_to = {change.new for change in changes if change.old != "spec_version: 1"}
                self.assertEqual(gone_to, {"events[0].home.municipality", "events[0].first_time_buyer"})
                self.assertEqual(migrate_data(found), (self.new, []))
                text = migrate_text(yaml.safe_dump(data, sort_keys=False)).text
                self.assertEqual(yaml.safe_load(text), self.new)

    def test_to_the_same_result(self):
        expected = _paid(self.new)
        # Ontario's 6,475 on 500,000 and Toronto's, less the refunds of 4,000 and 4,475 (test_ca_housing.py).
        self.assertIn((3, "tax", 4475.0, "CA: Ontario Ministry of Finance"), expected)
        for name, data in self.old.items():
            with self.subTest(name):
                self.assertEqual(_paid(migrate_data(data)[0]), expected)

    def test_none_is_read_any_more(self):
        for name, where in (("event", "events[0].home.municipality"), ("home", "events[0].home.municipality")):
            with self.subTest(name):
                self.assertIn(where, outdated(self.old[name]))
                with self.assertRaisesRegex(ValidationError, "life-model migrate"):
                    HouseholdSpec.model_validate(self.old[name])

    def test_comments_go_along(self):
        text = """\
spec_version: 2
meta: {name: t, start_year: 2026}
people:
  - {id: pat}
events:
  - action: buy_home
    person: pat
    at: {year: 2026}
    home:
      kind: home
      id: condo
      purchase_price: 500000
      expenses: {}
    canada:
      municipality: Toronto  # Queen Street
      # they never owned one
      first_time_buyer: true
"""
        moved = migrate_text(text)
        self.assertEqual(
            moved.text,
            """\
spec_version: 2
meta: {name: t, start_year: 2026}
people:
  - {id: pat}
events:
  - action: buy_home
    person: pat
    at: {year: 2026}
    home:
      kind: home
      id: condo
      purchase_price: 500000
      expenses: {}
      municipality: Toronto  # Queen Street
    # they never owned one
    first_time_buyer: true
""",
        )

    def test_a_home_owned_already_keeps_its_municipality(self):
        data = _household(purchase(500000, 100000))
        home = {"kind": "home", "id": "old", "purchase_price": 1000, "expenses": {}}
        data["people"][0]["housing"] = [{**home, "canada": {"municipality": "Toronto", "first_time_buyer": True}}]
        found, changes = migrate_data(data)
        self.assertEqual(found["people"][0]["housing"], [{**home, "municipality": "Toronto"}])
        self.assertIn("dropped", changes[1].new)

    def test_what_says_nothing_is_dropped(self):
        for block in ({}, None, {"municipality": None}, {"municipality": None, "first_time_buyer": None}):
            with self.subTest(block=block):
                data = copy.deepcopy(self.new)
                data["events"][0]["canada"] = block
                found, changes = migrate_data(data)
                self.assertEqual(found, self.new)
                self.assertTrue(all("dropped" in change.new for change in changes))
                self.assertEqual(yaml.safe_load(migrate_text(yaml.safe_dump(data, sort_keys=False)).text), self.new)

    def test_two_answers_are_for_the_writer_to_settle(self):
        data = copy.deepcopy(self.new)
        data["events"][0]["canada"] = {"first_time_buyer": False}
        with self.assertRaisesRegex(MigrationError, "first_time_buyer is given.*keep one"):
            migrate_data(data)


class TestTheLastYearInAHomeSoldBefore(unittest.TestCase):
    maxDiff = None
    FIELD = "last_lived_in_own_home"

    def household(self, **person) -> dict:
        """Pat, who buys a home, and sold one before."""
        spec = _household(purchase(500000, 100000))
        spec["people"][0] |= {"jobs": employee()["people"][0]["jobs"], **person}
        spec["people"][0]["accounts"].append({"kind": "tfsa", "country": "CA", "balance": 100, "opening_room": 0})
        return spec

    def setUp(self):
        self.new = self.household(**{self.FIELD: 2024})
        history = self.household(tax_history={"canada": {self.FIELD: 2024}})
        listed = self.household() | {"canada": {self.FIELD: [{"person": "pat", "year": 2024}]}}
        account = self.household()
        account["people"][0]["accounts"][1]["canada"] = {self.FIELD: 2024}
        self.old = {"tax_history": history, "household": listed, "account": account}

    def test_every_earlier_place_goes_to_the_person(self):
        for name, data in self.old.items():
            with self.subTest(name):
                found, (change,) = migrate_data(data)
                self.assertEqual(found, self.new)
                self.assertEqual(change.new, f"people[0].{self.FIELD}")
                self.assertEqual(migrate_data(found), (self.new, []))
                text = migrate_text(yaml.safe_dump(data, sort_keys=False)).text
                self.assertEqual(yaml.safe_load(text), self.new)

    def test_to_the_same_result(self):
        expected = _paid(self.new)
        self.assertNotEqual(expected, _paid(self.household()))  # (the home buyers' amount is lost)
        for name, data in self.old.items():
            with self.subTest(name):
                self.assertEqual(_paid(migrate_data(data)[0]), expected)

    def test_none_is_read_any_more(self):
        for name, data in self.old.items():
            with self.subTest(name):
                self.assertIn(f": people[0].{self.FIELD}. Run 'life-model migrate", outdated(data))
                with self.assertRaisesRegex(ValidationError, "life-model migrate"):
                    HouseholdSpec.model_validate(data)

    def test_the_rest_of_the_history_stays(self):
        block = {"designated_years": [2020], self.FIELD: 2024}
        found, _ = migrate_data(self.household(tax_history={"us": {"returns": []}, "canada": block}))
        (person,) = found["people"]
        self.assertEqual(person["tax_history"], {"us": {"returns": []}, "canada": {"designated_years": [2020]}})
        self.assertEqual(person[self.FIELD], 2024)
        found, _ = migrate_data(self.household(tax_history={"us": {"returns": []}, "canada": {self.FIELD: None}}))
        self.assertEqual(found["people"][0]["tax_history"], {"us": {"returns": []}})


if __name__ == "__main__":
    unittest.main()
