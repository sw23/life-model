# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved during its run keeps its scenario and the places its warnings were accepted at."""

import unittest

from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, household, job, person


class TestTheScenarioAndTheAcceptedWarnings(SavedHouseholdCase):
    def spec(self, **meta) -> dict:
        flat = {"kind": "rental", "id": "flat", "rent_monthly": 2_000}
        work = job(400_000, raise_pct=0, payroll={"withholding": "w4_default"}, end_year=2027)
        spec = household(person("John", "1980-03", [bank(50_000)], jobs=[work], housing=[flat]), state="CA")
        spec["meta"] |= meta
        return spec

    def test_the_scenario(self):
        for scenario in ("high_tax", "recession"):
            with self.subTest(scenario):
                saved = self.assert_goes_on(self.spec(scenario=scenario), 6, 12)
                self.assertEqual({one.meta.scenario for one in saved.values()}, {scenario})

    def test_warnings_accepted_at_one_place(self):
        """The one about a job is kept while the job is there."""
        rent = "default_rent_growth@people[john].housing[flat].rent_growth_pct"
        pay = "zero_growth@people[john].jobs[job].raise_pct"
        _, saved = self.saves(self.spec(accepted_warnings=[rent, pay]), 6, 30)
        self.assertEqual(saved[6].meta.accepted_warnings, [rent, pay])
        for month, copy in saved.items():
            with self.subTest(saved_after=month):
                self.assertIn(rent, copy.meta.accepted_warnings)
                codes = {found.code for found in validate_spec(copy)}
                self.assertFalse(codes & {"default_rent_growth", "unmatched_accepted_warning"}, codes)


if __name__ == "__main__":
    unittest.main()
