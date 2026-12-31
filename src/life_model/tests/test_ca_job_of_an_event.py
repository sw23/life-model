# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The ``canada`` block of a job that a ``change_job`` event starts: its pension adjustment lowers the next year's RRSP room, as
that of a job of ``jobs`` does (Income Tax Act, s.146(1) "RRSP deduction limit"; the CRA's Guide T4040, "RRSP deduction limit")."""

import unittest

import yaml

from ..api import build
from ..countries import item_block
from ..spec import loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_payroll import employee


def job(id: str, company: str, adjustment: float) -> dict:
    return {"id": id, "company": company, "salary_annual": 180000, "canada": {"pension_adjustment": adjustment}}


def household(*, company: str = "Example Consulting LLC") -> dict:
    """Pat leaves the first job in September 2026 and starts the second in October."""
    rrsp = {"kind": "rrsp", "country": "CA", "id": "rrsp", "balance": 1000, "opening_room": 0}
    spec = employee(jobs=[job("first", "Example Analytics", 15000)])
    spec["people"][0]["accounts"].append(rrsp)
    spec["meta"]["end_year"] = 2027
    spec["meta"]["accepted_warnings"] += ["fixed_growth"]
    change = {"action": "change_job", "person": "pat", "job": "first", "stop": True, "at": {"year": 2026, "month": 10}}
    spec["events"] = [{**change, "new_job": job("second", company, 5000)}]
    return spec


class TestAJobOfAnEvent(unittest.TestCase):
    def test_its_pension_adjustment_lowers_the_room(self):
        """18% of 2026's pay is more than 2027's limit when the pay is 195,000 (thirteen payments of 15,000), so the room is
        18% x 195,000 = 35,100, at most 35,390, less 20,000: 15,100."""
        for company in ("Example Consulting LLC", "Example Analytics"):
            with self.subTest(company=company):
                model = build(yaml.safe_dump(household(company=company)), seed=1, checks="strict")
                model.run()
                room = model.household.people["pat"].profile("CA").rooms["rrsp"]
                self.assertAlmostEqual(room.accrued, 15100, places=2)

    def test_a_household_saved_after_the_change_has_it(self):
        model = build(yaml.safe_dump(household()), seed=1)
        for _ in range(12):
            model.step()
        second = next(one for one in model.household.people["pat"].jobs if one.company == "Example Consulting LLC")
        self.assertEqual(item_block(second, "CA").pension_adjustment, 5000)
        saved = spec_from_model(model)
        self.assertEqual([one.canada.pension_adjustment for one in saved.people[0].jobs if one.canada], [5000])

    def test_a_non_residents(self):
        """A block of Canadian fields on the job of somebody who does not live in Canada is refused, as on a job of ``jobs``."""
        spec = household()
        spec["meta"]["default_country"] = "US"
        spec["people"][0] |= {"residency": [{"country": "US", "state": "TX"}], "jobs": []}
        spec["people"][0]["accounts"].pop()
        spec["events"][0] |= {"job": None, "stop": False}
        found = [
            one.path for one in validate_spec(loads(yaml.safe_dump(spec))) if one.code == "country_data_incomplete"
        ]
        self.assertTrue(any("new_job.canada" in str(path) for path in found), found)


if __name__ == "__main__":
    unittest.main()
