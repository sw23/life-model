# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A scheduled job change of a person who has died does nothing: nobody is hired, paid or taxed after their death."""

import unittest

from ..invariants import check_model
from ..spec import build_household
from .spec_helpers import fixture_config, spec_of


def _household(death_age: int) -> dict:
    """A couple; Alex leaves a job in January 2028, starts another in May 2028 and leaves that one in June 2029."""
    people = [
        {
            "id": pid,
            "name": name,
            "age": 40,
            "birth": "1986-01",
            "retirement_age": 65,
            "mortality": "fixed_age",
            "death_age": death_age if pid == "alex" else 90,
            "spending": {"amount_annual": 20000, "growth_pct": 0},
            "accounts": [{"kind": "bank", "id": f"{pid}_bank", "balance": 100000}],
        }
        for pid, name in (("alex", "Alex"), ("sam", "Sam"))
    ]
    people[0]["jobs"] = [{"id": "job1", "company": "Employer A", "salary_annual": 50000}]
    new_job = {"id": "job2", "company": "Employer B", "salary_annual": 60000}
    return {
        "spec_version": 1,
        "meta": {"name": "Synthetic", "start_year": 2026, "end_year": 2030},
        "people": people,
        "relationships": {"marriages": [{"spouses": ["alex", "sam"], "filing_status": "joint"}]},
        "events": [
            {"person": "alex", "action": "change_job", "at": {"year": 2028, "month": 1}, "job": "job1", "stop": True,
             "severance": 5000},
            {"person": "alex", "action": "change_job", "at": {"year": 2028, "month": 5}, "new_job": new_job},
            {"person": "alex", "action": "change_job", "at": {"year": 2029, "month": 6}, "job": "job2", "stop": True},
        ],
    }  # fmt: skip


class TestChangeJobAfterDeath(unittest.TestCase):
    def _run(self, death_age: int):
        model = build_household(spec_of(_household(death_age)), config=fixture_config()).model
        model.run()
        return model

    def test_a_dead_person_is_not_hired_or_paid(self):
        model = self._run(death_age=41)  # dies in 2027
        alex = model.household.people["alex"]
        self.assertTrue(alex.is_deceased)
        wages = [e for e in model.ledger.between(0) if str(getattr(e.kind, "value", e.kind)) == "wage"]
        self.assertTrue(wages)
        self.assertLessEqual(max(e.year for e in wages), 2027)
        self.assertTrue(all(job.retired for job in alex.jobs))
        self.assertEqual(alex.cash, 0)
        self.assertEqual([str(v) for v in check_model(model)], [])

    def test_a_living_person_still_changes_jobs(self):
        model = self._run(death_age=80)
        wages = [e for e in model.ledger.between(0) if str(getattr(e.kind, "value", e.kind)) == "wage"]
        self.assertTrue(any(e.year == 2028 and e.source == "Employer B" for e in wages))
        self.assertFalse(any(e.year == 2030 for e in wages))


if __name__ == "__main__":
    unittest.main()
