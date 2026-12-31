# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved during a run keeps the CPP record that its workers have from the run, with or without a ``ca_cpp`` entry."""

import unittest

import yaml

from ..api import build
from ..spec import dumps, spec_from_model
from .test_ca_payroll import employee


def worker(**robin) -> dict:
    """Pat, and Robin, who is paid 80,000 from 2026 and dies in March 2031 at 32."""
    spec = employee(birth="1970-01", age=56, jobs=[], retirement_age=60)
    pat = spec["people"][0]
    pat["accounts"][0]["balance"] = 200000
    robin = {**pat, "id": "robin", "name": "Robin", "birth": "1999-01", "age": 27, "retirement_age": 65, **robin}
    robin["accounts"] = [{**pat["accounts"][0], "id": "second", "balance": 20000}]
    robin["jobs"] = [{"id": "job", "company": "Example Analytics", "salary_annual": 80000}]
    spec["people"].append(robin)
    spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [{"action": "die", "person": "robin", "at": {"year": 2031, "month": 3}}]
    spec["meta"]["end_year"] = 2032
    return spec


class TestASavedRecord(unittest.TestCase):
    def received(self, model) -> "list[float]":
        """Pat's CPP survivor's pension of 2031 and 2032, and the death benefit."""
        returns = model.household.people["pat"].profile("CA").returns
        lines = [returns[year].detail.lines for year in (2031, 2032)]
        return [lines[0]["T1:11400"], lines[1]["T1:11400"], lines[0]["T1:13000"]]

    def test_a_worker_who_dies_after_the_save(self):
        for entry in (None, {"program": "ca_cpp", "earnings_history": {2024: 60000, 2025: 60000}}):
            with self.subTest(entry=entry):
                text = yaml.safe_dump(worker(**({} if entry is None else {"public_pensions": [entry]})))
                whole = build(text, seed=1, checks="strict")
                whole.run()
                saved = build(text, seed=1)
                while (saved.year, saved.month) <= (2029, 12):
                    saved.step()
                spec = spec_from_model(saved)
                (kept,) = spec.people[1].public_pensions
                years = {} if entry is None else entry["earnings_history"]
                self.assertEqual(kept.earnings_history, {**years, **dict.fromkeys(range(2026, 2030), 80000)})
                self.assertIsNone(kept.claim_age)
                again = build(dumps(spec), seed=1, checks="strict")
                again.run()
                for ours, theirs in zip(self.received(again), self.received(whole), strict=True):
                    self.assertAlmostEqual(ours, theirs, places=2)
                self.assertGreater(self.received(whole)[1], 5000)
                self.assertEqual(self.received(whole)[2], 2500)

    def test_somebody_without_work(self):
        """No record, no entry."""
        saved = build(yaml.safe_dump(worker()), seed=1)
        saved.step()
        self.assertEqual(spec_from_model(saved).people[0].public_pensions, [])


if __name__ == "__main__":
    unittest.main()
