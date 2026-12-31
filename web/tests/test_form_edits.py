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


def catalog() -> dict:
    """What the simulator tells the page of the regions and the usual growth rates."""
    spec = importlib.util.spec_from_file_location("web_bridge_for_edits", BRIDGE)
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    return bridge.catalog()


def edit_results() -> dict:
    """What form_edits.mjs prints: the edited households, and what it works out for some (``paid with``, ``timed in``)."""
    examples = {row["name"]: to_data(api.example_spec(row["name"])) for row in api.list_examples()}
    known = catalog()
    given = {"examples": examples, "regions": known["regions"], "rates": known["rates"]}
    done = subprocess.run(["node", str(EDITS)], input=json.dumps(given), capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr)
    return json.loads(done.stdout)


def edited_households() -> dict:
    return {name: household for name, household in edit_results().items() if "people" in household}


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

    def test_a_new_salary_is_what_the_job_would_pay_until_it_is_changed(self):
        unchanged = {country: household for _, country, household in self.new_households("unchanged")}
        edits = ("add change_job", "change_job added, two years later", "change_job added, the job goes on")
        for name, country, household in self.new_households(*edits):
            with self.subTest(name):
                self.assertNotEqual(household, unchanged[country])
                pay = [
                    [round(row["Income"], -1) for row in api.summarize(api.run(each))["yearly"][:15]]
                    for each in (unchanged[country], household)
                ]
                self.assertEqual(*pay)

    def test_a_new_salary_that_nobody_entered_never_changes_what_a_job_pays(self):
        added = "change_job added, "
        labels = {name.partition(added)[2] for name in self.households if added in name}
        self.assertGreaterEqual(labels, {"then the salary", "then growth of pay", "at an age, then the age", "then CA"})
        for name, _, household in self.new_households(*(added + label for label in labels - {"the job ends"})):
            with self.subTest(name):
                runs = [api.run(each) for each in (household, {**household, "events": []})]
                pay, usual = ([row["Income"] for row in api.summarize(run)["yearly"]] for run in runs)
                for year, (is_paid, would_be) in enumerate(zip(pay, usual, strict=True)):
                    self.assertAlmostEqual(is_paid, would_be, delta=5, msg=f"year {year}")  # it is a whole number

    def test_a_home_bought_is_paid_for_in_full(self):
        purchases = {
            name: household for name, household in self.households.items() if "not saying what is paid, " in name
        }
        self.assertEqual(len(purchases) % 4, 0)
        self.assertGreater(len(purchases), 0)
        for name, household in purchases.items():
            with self.subTest(name):
                event = household["events"][-1]
                home = event["home"]
                owed = home.get("mortgage", {}).get("original_amount", 0)
                self.assertEqual(event["down_payment"] + owed, home["purchase_price"])
                self.assertEqual("mortgage" in home, "with a loan" in name or name.endswith("what is paid"))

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
