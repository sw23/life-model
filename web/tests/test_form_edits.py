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

    def test_a_new_household_can_afford_what_is_added(self):
        for name, household in self.households.items():
            if name.startswith(("new: add ", "new: Alex: add ")):
                with self.subTest(name):
                    self.assertEqual(api.summarize(api.run(household))["shortfall_years"], [])


if __name__ == "__main__":
    unittest.main()
