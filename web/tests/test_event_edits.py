# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the form works out for an event is what the simulator does (needs Node 22.18 or later)."""

import sys
import unittest
from pathlib import Path

from life_model import api
from life_model.config.scenarios import list_scenarios

sys.path.append(str(Path(__file__).parent))
from test_form_edits import edit_results


class TestEventEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = edit_results()

    def named(self, prefix: str):
        return ((name, result) for name, result in self.results.items() if name.startswith(prefix))

    def test_a_new_salary_is_what_the_job_would_pay_at_the_household_s_own_growth(self):
        paid = dict(self.named("paid with "))
        self.assertGreater(len(paid), len(list_scenarios()))
        del paid["paid with stochastic"]  # goes by the average
        for name, result in paid.items():
            with self.subTest(name):
                household = result["household"]
                runs = [api.run(each, seed=1) for each in (household, {**household, "events": []})]
                pay, usual = ([row["Income"] for row in api.summarize(run)["yearly"]] for run in runs)
                for year, (is_paid, would_be) in enumerate(zip(pay, usual, strict=True)):
                    self.assertAlmostEqual(is_paid, would_be, delta=5, msg=f"year {year}")  # it is a whole number
                self.assertAlmostEqual(result["growth"], runs[0].deflators[2034])

    def test_an_event_by_age_is_in_the_year_it_was_in(self):
        for name, result in self.named("timed in "):
            for by in ("byAge", "back"):
                with self.subTest(name, by=by):
                    household = result[by]
                    self.assertEqual([f.message for f in api.validate(household) if f.level == "error"], [])
                    runs = [api.run(each, seed=1) for each in (household, {**household, "events": []})]
                    spent, usual = (
                        {row["Year"]: row["Spending"] for row in api.summarize(run)["yearly"]} for run in runs
                    )
                    extra = [year for year, amount in spent.items() if amount - usual[year] > 9000]
                    self.assertEqual(extra, [result["year"]])


if __name__ == "__main__":
    unittest.main()
