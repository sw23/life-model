# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``jobs[].stock_plan.refresher_delay_years``: how many years after the plan starts its first refresher grant comes. Earlier files
call it ``refresher_start_year``."""

import copy
import unittest

from .. import api
from ..spec import SpecValidationError, build_model, spec_from_model, to_data
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .spec_helpers import minimal, spec_of

JOB = {"id": "job", "company": "Co", "salary_annual": 80000, "raise_pct": "economy"}
PLAN = {"refresher_value": 20000, "vesting_schedule_pct": [100]}


def _household(name: str, version: int = 2) -> dict:
    """Alex has a stock plan, and an event changes their job to one with another."""
    data = minimal(jobs=[{**JOB, "stock_plan": {**PLAN, name: 2}}])
    if version == 1:
        data["people"][0]["state"] = "CA"
    else:
        data["people"][0]["residency"] = [{"state": "CA"}]
    new_job = {**JOB, "id": "next", "stock_plan": {**PLAN, name: 0}}
    at = {"year": 2029}
    event = {"action": "change_job", "person": "alex", "at": at, "job": "job", "stop": True, "new_job": new_job}
    return {"spec_version": version, **data, "events": [event]}


class TestRefresherDelayYears(unittest.TestCase):
    def test_the_first_refresher(self):
        first = {}
        for delay in (0, 1, 3):
            data = minimal(jobs=[{**JOB, "stock_plan": {**PLAN, "refresher_delay_years": delay}}])
            ledger = api.run(data, seed=1).ledger
            first[delay] = int(ledger[ledger["kind"] == "vest"]["year"].min()) if len(ledger) else None
        # A grant vests in full a year after it is made.
        self.assertEqual(first, {0: 2027, 1: 2028, 3: 2030})

    def test_built_and_saved_again(self):
        model = build_model(spec_of(minimal(jobs=[{**JOB, "stock_plan": {**PLAN, "refresher_delay_years": 3}}])))
        (job,) = to_data(spec_from_model(model))["people"][0]["jobs"]
        self.assertEqual(job["stock_plan"]["refresher_delay_years"], 3)

    def test_an_earlier_file(self):
        new = _household("refresher_delay_years")
        results = []
        for version in (1, 2):
            with self.subTest(version=version):
                migrated, changes = migrate_data(_household("refresher_start_year", version))
                self.assertEqual(migrated, new)
                said = [str(change) for change in changes]
                plan = "people[0].jobs[0].stock_plan"
                self.assertIn(f"{plan}.refresher_start_year -> {plan}.refresher_delay_years", said)
                plan = "events[0].new_job.stock_plan"
                self.assertIn(f"{plan}.refresher_start_year -> {plan}.refresher_delay_years", said)
                results.append(api.run(migrated, seed=1).model_frame)
        now = api.run(copy.deepcopy(new), seed=1).model_frame
        self.assertTrue(all(frame.equals(now) for frame in results))

    def test_beside_a_stock_purchase_plan_of_format_1(self):
        data = _household("refresher_start_year", 1)
        data["people"][0]["jobs"][0]["stock_plan"]["espp_contribution_pct"] = 10
        (job,) = migrate_data(data)[0]["people"][0]["jobs"]
        self.assertEqual(job["stock_plan"], {**PLAN, "refresher_delay_years": 2})
        self.assertEqual(job["espp"], {"contribution_pct": 10})

    def test_the_text_keeps_its_comments(self):
        text = """\
spec_version: 2
people:
  - id: alex
    jobs:
      - company: Co
        stock_plan:
          refresher_value: 20000
          refresher_start_year: 2  # after the cliff
"""
        migrated = migrate_text(text)
        self.assertTrue(migrated.comments_kept)
        self.assertEqual(
            migrated.text, text.replace("refresher_start_year: 2  # after", "refresher_delay_years: 2  # after")
        )

    def test_a_file_that_is_not_migrated(self):
        self.assertIn("life-model migrate", outdated(_household("refresher_start_year")))
        with self.assertRaisesRegex(SpecValidationError, "life-model migrate"):
            api.run(_household("refresher_start_year"))
        both = _household("refresher_start_year")
        both["people"][0]["jobs"][0]["stock_plan"]["refresher_delay_years"] = 2
        with self.assertRaisesRegex(MigrationError, "keep one"):
            migrate_data(both)


if __name__ == "__main__":
    unittest.main()
