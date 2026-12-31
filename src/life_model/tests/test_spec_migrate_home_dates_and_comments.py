# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating a home's purchase date that is given twice, and the comments of a ``canada`` block that moves
(:mod:`life_model.spec.migrate`)."""

import re
import unittest

import yaml

from ..spec.migrate import MigrationError, migrate_data, migrate_text
from .spec_helpers import minimal

HEAD = """\
spec_version: 2
meta: {name: early, start_year: 2026}
people:
  - id: pat
    name: Pat
    accounts:
      - kind: tfsa
        country: CA
"""
BUYS = """\
events:
  - action: buy_home
    home:
      id: h
"""


def _dated(*months, given=None) -> dict:
    """A home whose months of purchase the household lists, and its own ``purchase_year``."""
    home = {"kind": "home", "id": "house", "purchase_price": 1, "expenses": {}}
    home |= {} if given is None else {"purchase_year": given}
    listed = [{"home": "house", "month": month} for month in months]
    return {**minimal(jobs=[], housing=[home]), "spec_version": 2, "canada": {"home_purchases": listed}}


class TestAPurchaseDateGivenTwice(unittest.TestCase):
    def test_dates_that_agree(self):
        for given in (None, 2024, "2024", "2024-11"):
            with self.subTest(given=given):
                found, _ = migrate_data(_dated("2024-11", given=given))
                self.assertEqual(found["people"][0]["housing"][0]["purchase_year"], "2024-11")

    def test_dates_that_do_not_are_refused(self):
        for given in (2021, "2021", "2024-05"):
            with self.subTest(given=given), self.assertRaises(MigrationError) as refused:
                migrate_data(_dated("2024-11", given=given))
            self.assertEqual(
                str(refused.exception),
                f"canada.home_purchases[0] (home: house) says 2024-11 and people[0].housing[0].purchase_year {given}: keep one",
            )

    def test_two_months_for_one_home(self):
        with self.assertRaisesRegex(
            MigrationError, r"home_purchases\[1\].* says 2023-02 and .*home_purchases\[0\].* 2024-11: keep"
        ):
            migrate_data(_dated("2024-11", "2023-02"))
        found, _ = migrate_data(_dated("2024-11", "2024-11"))
        self.assertEqual(found["people"][0]["housing"][0]["purchase_year"], "2024-11")


class TestTheCommentsOfABlockThatMoves(unittest.TestCase):
    def _moved(self, text: str) -> str:
        moved = migrate_text(text)
        self.assertTrue(moved.comments_kept)
        self.assertEqual(yaml.safe_load(moved.text), migrate_data(yaml.safe_load(text))[0])
        self.assertEqual(sorted(re.findall(r"# (C\d)", moved.text)), sorted(re.findall(r"# (C\d)", text)))
        return moved.text

    def test_the_last_year_in_a_home_sold_before_the_run(self):
        for name, block in {
            "one line": """\
        # C1
        canada: {last_lived_in_own_home: 2020}  # C2
""",
            "on every line": """\
        # C1
        canada:  # C2
          # C3
          last_lived_in_own_home: 2020  # C4
          # C5
""",
            "beside a field that stays": """\
        # C1
        canada:  # C2
          opened: 2024  # C3
          last_lived_in_own_home: 2020  # C4
""",
        }.items():
            for household in ("", "canada: {designated_years: []}\n", "canada:\n  designated_years: []  # C6\n"):
                with self.subTest(name=name, household=household):
                    self._moved(HEAD + block + household)

    def test_they_go_with_the_value(self):
        text = self._moved(HEAD + "        # C1: the flat\n        canada: {last_lived_in_own_home: 2020}  # C2\n")
        self.assertEqual(
            text,
            HEAD + "# C1: the flat\ncanada:\n  last_lived_in_own_home:\n    - {person: pat, year: 2020}  # C2\n",
        )

    def test_the_block_of_a_home_that_an_event_buys(self):
        for name, block in {
            "one line": "      # C1\n      canada: {municipality: Toronto}  # C2\n",
            "on every line": """\
      # C1
      canada:  # C2
        # C3
        municipality: Toronto  # C4
        # C5
        first_time_buyer: true  # C6
""",
        }.items():
            for given in ("", "    canada: {closing: 1}  # C7\n", "    canada:  # C7\n      closing: 1  # C8\n"):
                with self.subTest(name=name, given=given):
                    self._moved(HEAD + BUYS + block + given)


if __name__ == "__main__":
    unittest.main()
