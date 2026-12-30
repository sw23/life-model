# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Every edit the web app's form offers leaves a household the simulator accepts (needs Node 22.18 or later)."""

import importlib.util
import json
import subprocess
import unittest
from pathlib import Path

from life_model import api
from life_model.countries import get_country
from life_model.spec.io import to_data

EDITS = Path(__file__).with_name("form_edits.mjs")
BRIDGE = Path(__file__).resolve().parents[1] / "src" / "engine" / "bridge.py"


def simulated_regions() -> dict:
    """The regions the page's menus offer."""
    spec = importlib.util.spec_from_file_location("web_bridge_for_edits", BRIDGE)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    return bridge.catalog()["regions"]


def edited_households() -> dict:
    examples = {row["name"]: to_data(api.example_spec(row["name"])) for row in api.list_examples()}
    given = {"examples": examples, "regions": simulated_regions()}
    done = subprocess.run(["node", str(EDITS)], input=json.dumps(given), capture_output=True, text=True, check=False)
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

    def new_households(self, *edits: str):
        """New households in every country, after each of `edits` that applies there."""
        for name, household in self.households.items():
            start, _, edit = name.partition(": ")
            if start.startswith("new in ") and edit in edits:
                yield name, start.removeprefix("new in "), household

    def test_a_new_household_has_no_warnings(self):
        edits = ("unchanged", "starts a year later", "starts a year earlier", "add a spouse", "Alex: retired at 72")
        for name, _, household in self.new_households(*edits):
            with self.subTest(name):
                self.assertEqual([f.message for f in api.validate(household)], [])

    def test_a_new_household_is_in_its_country(self):
        for name, country, household in self.new_households("unchanged"):
            with self.subTest(name):
                summary = api.summarize(api.run(household))
                self.assertEqual(summary.get("currency", "USD"), get_country(country).currency.code)

    def test_a_new_household_can_afford_what_is_added(self):
        for name, household in self.households.items():
            start, _, edit = name.partition(": ")
            if start.startswith("new in ") and edit.removeprefix("Alex: ").startswith("add "):
                with self.subTest(name):
                    self.assertEqual(api.summarize(api.run(household))["shortfall_years"], [])

    def test_a_household_that_changes_country_runs(self):
        for name, household in self.households.items():
            _, _, country = name.partition(": move to ")
            if country and not country.endswith("back"):
                with self.subTest(name):
                    summary = api.summarize(api.run(household, seed=1))
                    self.assertEqual(summary.get("currency", "USD"), get_country(country).currency.code)
                    self.assertEqual(summary["conservation_failures"], [])


if __name__ == "__main__":
    unittest.main()
