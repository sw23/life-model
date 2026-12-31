# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating the facts of returns from before the run to the person: the household's ``canada`` block of format 2's development
versions, by person, and the U.S. field that was directly in ``tax_history``."""

import copy
import json
import re
import unittest
from pathlib import Path

import yaml

from ..spec import HouseholdSpec, loads
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated

HEAD = """\
# A synthetic household.
spec_version: 2
meta: {name: early, start_year: 2026, end_year: 2028, default_country: CA}
people:
  - id: pat
    name: Pat
    age: 40
    retirement_age: 65
    residency: [{country: CA, province: 'ON'}]
    spending: {amount_annual: 30000}
"""
KIM = """\
  - id: kim
    name: Kim
    age: 40
    retirement_age: 65
    residency: [{country: CA, province: 'ON'}]
"""
BLOCK = """\
canada:
  earlier_returns:
    # Pat's notice of assessment.
    - {person: pat, year: 2025, net_income: 30000}  # line 23600
    - person: kim
      year: 2025
      net_income: 20000
      rent_annual: 12000  # the flat
    - {person: pat, year: 2024, net_income: 29000}
  child_benefit_recipients: [{person: kim}]
  designated_years:
    - {person: kim, years: [2015, 2016]}
  last_lived_in_own_home:
    - {person: kim, year: 2016}
"""
MOVED = """\
# A synthetic household.
spec_version: 2
meta: {name: early, start_year: 2026, end_year: 2028, default_country: CA}
people:
  - id: pat
    name: Pat
    age: 40
    retirement_age: 65
    residency: [{country: CA, province: 'ON'}]
    spending: {amount_annual: 30000}
    # Pat's notice of assessment.
    # line 23600
    tax_history:
      canada: {returns: [{year: 2025, net_income: 30000}, {year: 2024, net_income: 29000}]}
  - id: kim
    name: Kim
    age: 40
    retirement_age: 65
    residency: [{country: CA, province: 'ON'}]
    # the flat
    tax_history:
      canada:
        returns: [{year: 2025, net_income: 20000, rent_annual: 12000}]
        designated_years: [2015, 2016]
    last_lived_in_own_home: 2016
tax_elections:
  - {election: child_benefit_recipient, person: kim}
"""


def household(**fields) -> dict:
    return yaml.safe_load(HEAD) | fields


class TestTheHouseholdsBlock(unittest.TestCase):
    maxDiff = None

    def test_each_field_goes_to_what_it_describes(self):
        found, changes = migrate_data(yaml.safe_load(HEAD + KIM + BLOCK))
        self.assertEqual(found, yaml.safe_load(MOVED))
        HouseholdSpec.model_validate(found)
        self.assertIsNone(outdated(found))
        self.assertEqual(migrate_data(found), (found, []))
        self.assertEqual(
            {change.old: change.new for change in changes},
            {
                "canada.earlier_returns[0] (person: pat)": "people[0].tax_history.canada.returns[0]",
                "canada.earlier_returns[1] (person: kim)": "people[1].tax_history.canada.returns[0]",
                "canada.earlier_returns[2] (person: pat)": "people[0].tax_history.canada.returns[1]",
                "canada.designated_years[0] (person: kim)": "people[1].tax_history.canada.designated_years",
                "canada.last_lived_in_own_home[0] (person: kim)": "people[1].last_lived_in_own_home",
                "canada.child_benefit_recipients[0] (person: kim)": "tax_elections[0] (election: child_benefit_recipient)",
            },
        )

    def test_the_text(self):
        self.assertEqual(migrate_text(HEAD + KIM + BLOCK).text, MOVED)

    def test_json(self):
        text = json.dumps(yaml.safe_load(HEAD + KIM + BLOCK))
        self.assertEqual(json.loads(migrate_text(text).text), yaml.safe_load(MOVED))

    def test_every_layout_keeps_its_comments(self):
        """The text parses to what the data gives, with each comment once, for blocks on one line and on several."""
        for name, block in {
            "one line": "canada: {earlier_returns: [{person: pat, year: 2025, net_income: 1}]}  # C1\n",
            "a list on one line": "# C1\ncanada:  # C2\n  designated_years: [{person: pat, years: [2020]}]  # C3\n",
            "items on several": "canada:  # C1\n  # C2\n  earlier_returns:  # C3\n    # C4\n    - person: pat  # C5\n"
            "      year: 2025\n      net_income: 1  # C6\n",
            "a recipient only": "# C1\ncanada:\n  child_benefit_recipients:  # C2\n    - {person: pat}  # C3\n",
            "empty": "canada: {}  # C1\n",
        }.items():
            for people in (HEAD, HEAD + KIM):
                for after in (
                    "",
                    "tax_elections: [{election: pension_split, person: pat, share: none}]\n",
                    "events: []\n",
                ):
                    with self.subTest(name=name, people=len(people), after=after):
                        text = people + block + after
                        moved = migrate_text(text)
                        self.assertTrue(moved.comments_kept)
                        self.assertEqual(yaml.safe_load(moved.text), migrate_data(yaml.safe_load(text))[0])
                        self.assertNotIn("canada", yaml.safe_load(moved.text))
                        counts = [sorted(re.findall(r"# (C\d)", one)) for one in (moved.text, text)]
                        self.assertEqual(*counts)

    def test_a_person_who_already_has_a_history(self):
        data = household(canada={"last_lived_in_own_home": [{"person": "pat", "year": 2020}]})
        years = household(canada={"designated_years": [{"person": "pat", "years": [2020]}]})
        block = {"designated_years": [2020]}
        returns = [{"year": 2025, "net_income": 1}]
        for start, given, expected, lived in (
            (data, {"us": {}}, {"us": {}}, 2020),
            (data, {"canada": {"designated_years": [2019]}}, {"canada": {"designated_years": [2019]}}, 2020),
            (years, {}, {"canada": block}, None),
            (years, {"us": {}}, {"us": {}, "canada": block}, None),
            (years, {"canada": {"returns": returns}}, {"canada": {"returns": returns, **block}}, None),
        ):
            with self.subTest(given=given, lived=lived):
                both = copy.deepcopy(start)
                both["people"][0]["tax_history"] = given
                moved = migrate_text(yaml.safe_dump(both, sort_keys=False))
                for found in (migrate_data(both)[0], yaml.safe_load(moved.text)):
                    (person,) = found["people"]
                    self.assertEqual((person["tax_history"], person.get("last_lived_in_own_home")), (expected, lived))
        for earlier in (
            {"tax_history": {"canada": {"last_lived_in_own_home": 2019}}},
            {"last_lived_in_own_home": 2019},
        ):
            with self.subTest(earlier=earlier):
                both = copy.deepcopy(data)
                both["people"][0] |= earlier
                with self.assertRaisesRegex(MigrationError, r"last_lived_in_own_home is given.*keep one"):
                    migrate_data(both)

    def test_what_cannot_be_placed_is_refused(self):
        lee = {"person": "lee", "year": 2020}
        years = {"person": "pat", "years": [2020]}
        for block, why in (
            ({"last_lived_in_own_home": [lee]}, r"last_lived_in_own_home\[0\] names 'lee', who is no person"),
            ({"designated_years": [years, years]}, r"designated_years\[1\] is pat's second"),
            ({"earlier_returns": [2025]}, r"earlier_returns is no list of entries by person"),
            ({"earlier_returns": {"pat": 1}}, r"earlier_returns is no list of entries by person"),
        ):
            with self.subTest(block=block), self.assertRaisesRegex(MigrationError, why):
                migrate_data(household(canada=block))

    def test_a_field_it_does_not_know_stays_for_the_schema_to_refuse(self):
        found, _ = migrate_data(household(canada={"earlier_return": [], "designated_years": None}))
        self.assertEqual(found["canada"], {"earlier_return": []})
        with self.assertRaisesRegex(ValueError, "canada"):
            HouseholdSpec.model_validate(found)

    def test_the_year_an_account_had(self):
        """The spelling before that, on any registered account, goes to the person in one change."""
        account = {"kind": "tfsa", "country": "CA", "canada": {"last_lived_in_own_home": 2020}}
        data = household()
        data["people"][0]["accounts"] = [account]
        found, (change,) = migrate_data(data)
        self.assertEqual(found["people"][0]["last_lived_in_own_home"], 2020)
        self.assertNotIn("tax_history", found["people"][0])
        self.assertNotIn("canada", found)
        self.assertEqual(change.old, "people[0].accounts[0].canada.last_lived_in_own_home")
        self.assertEqual(change.new, "people[0].last_lived_in_own_home")


class TestTheUSField(unittest.TestCase):
    FIELD = "ira_deducted_after_70_half"

    def test_it_goes_into_the_us_block(self):
        text = HEAD + f"    tax_history:  # C1\n      # C2\n      {self.FIELD}: 9000  # C3\n"
        moved = migrate_text(text)
        self.assertEqual(
            moved.text, HEAD + f"    tax_history:  # C1\n      # C2\n      us: {{{self.FIELD}: 9000}}  # C3\n"
        )
        self.assertEqual(
            [(change.old, change.new) for change in moved.changes],
            [(f"people[0].tax_history.{self.FIELD}", f"people[0].tax_history.us.{self.FIELD}")],
        )
        HouseholdSpec.model_validate(yaml.safe_load(moved.text))
        one_line = migrate_text(HEAD + f"    tax_history: {{{self.FIELD}: 9000}}  # C1\n")
        self.assertEqual(one_line.text, HEAD + f"    tax_history: {{us: {{{self.FIELD}: 9000}}}}  # C1\n")

    def test_beside_canadian_facts(self):
        data = household(canada={"designated_years": [{"person": "pat", "years": [2020]}]})
        data["people"][0]["tax_history"] = {self.FIELD: 9000}
        found, _ = migrate_data(data)
        self.assertEqual(
            found["people"][0]["tax_history"], {"us": {self.FIELD: 9000}, "canada": {"designated_years": [2020]}}
        )

    def test_unset_and_twice(self):
        data = household()
        data["people"][0]["tax_history"] = {self.FIELD: None}
        self.assertNotIn("tax_history", migrate_data(data)[0]["people"][0])
        data["people"][0]["tax_history"] = {self.FIELD: 1, "us": {self.FIELD: 2}}
        with self.assertRaisesRegex(MigrationError, "keep one"):
            migrate_data(data)

    def test_the_old_spelling_is_refused(self):
        with self.assertRaisesRegex(ValueError, rf"tax_history\.us\.{self.FIELD}.*life-model migrate"):
            loads(HEAD + f"    tax_history: {{{self.FIELD}: 9000}}\n")


class TestTheGuide(unittest.TestCase):
    def test_it_has_every_field(self):
        guide = Path(__file__).resolve().parents[3] / "docs" / "migrating-specs.md"
        if not guide.is_file():
            self.skipTest("the docs are not installed")
        text = guide.read_text(encoding="utf-8")
        for name in (
            "canada.earlier_returns[]",
            "canada.designated_years[]",
            "canada.last_lived_in_own_home[]",
            "canada.child_benefit_recipients[]",
            "tax_history.ira_deducted_after_70_half",
        ):
            with self.subTest(name=name):
                self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
