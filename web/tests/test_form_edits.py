# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Every edit the web app's form offers leaves a household the simulator accepts (needs Node 22.18 or later)."""

import json
import subprocess
import unittest
from pathlib import Path

from life_model import api
from life_model.spec.io import to_data

EDITS = Path(__file__).with_name("form_edits.mjs")


def edited_households() -> dict:
    examples = {row["name"]: to_data(api.example_spec(row["name"])) for row in api.list_examples()}
    done = subprocess.run(["node", str(EDITS)], input=json.dumps(examples), capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr)
    return json.loads(done.stdout)


class TestFormEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.households = edited_households()

    def test_every_edit_is_valid(self):
        for name, household in self.households.items():
            with self.subTest(name):
                errors = [f"{f.path}: {f.message}" for f in api.validate(household) if f.level == "error"]
                self.assertEqual(errors, [])

    def test_a_new_household_has_no_warnings(self):
        for edit in ("unchanged", "starts a year later", "starts a year earlier", "add a spouse"):
            with self.subTest(edit):
                self.assertEqual([f.message for f in api.validate(self.households[f"new: {edit}"])], [])
        for edit in ("unchanged", "starts a year later", "add a spouse", "Alex: retired at 72"):
            with self.subTest(edit, country="CA"):
                self.assertEqual([f.message for f in api.validate(self.households[f"new in Canada: {edit}"])], [])

    def can_afford_what_is_added(self, new: str):
        for name, household in self.households.items():
            if name.startswith((f"{new}: add ", f"{new}: Alex: add ")):
                with self.subTest(name):
                    self.assertEqual(api.summarize(api.run(household))["shortfall_years"], [])

    def test_a_new_household_can_afford_what_is_added(self):
        self.can_afford_what_is_added("new")

    def test_a_new_household_in_canada_can_afford_what_is_added(self):
        self.can_afford_what_is_added("new in Canada")

    def test_a_household_that_changes_country_runs(self):
        for name, household in self.households.items():
            if name.endswith(": move to the other country"):
                with self.subTest(name):
                    summary = api.summarize(api.run(household, seed=1))
                    self.assertEqual(summary.get("currency"), None if name.startswith("new in Canada") else "CAD")
                    self.assertEqual(summary["conservation_failures"], [])


if __name__ == "__main__":
    unittest.main()
