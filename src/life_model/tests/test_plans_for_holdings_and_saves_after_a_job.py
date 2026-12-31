# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple's contribution plans for an account with a kind and a fixed-income holding, and households saved after a job has
ended or a year has turned.

A fixed-income holding says what it is with a word (``"bond_fund"``), not with an account kind, so it shares no room with
an IRA or an HSA. A saved household writes no contributions for a plan whose job is not written, and no salary for a
pension whose benefit is a stated amount.
"""

import unittest
import warnings

from ..spec import build_model, spec_from_model
from ..spec.schema import HouseholdSpec


def person(pid: str, accounts: list, plans: tuple = (), **more) -> dict:
    return {
        "id": pid,
        "name": pid.title(),
        "age": 58,
        "birth": "1967-06",
        "retirement_age": 60,
        "residency": [{"state": "TX"}],
        "spending": {"amount_annual": 30000, "growth_pct": 2},
        "jobs": [{"id": f"{pid}_job", "company": "Example Co", "salary_annual": 90000, "raise_pct": 2}],
        "accounts": [{"kind": "bank", "id": f"{pid}_bank", "balance": 50000}, *accounts],
        "contribution_plans": list(plans),
        **more,
    }


def model(*people: dict, **more):
    meta = {"name": "plans", "start_year": 2026, "end_year": 2030}
    return build_model(HouseholdSpec.model_validate({"spec_version": 2, "meta": meta, "people": list(people), **more}))


class TestPlansOfACouple(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")

    def test_a_plan_for_an_ira_beside_one_for_a_holding(self):
        """Both spouses have plans, so their cash is looked at together: the holding takes its 3,000 a year."""
        holdings = (
            {"instrument": "bond_fund"},
            {"instrument": "cd", "maturity": "2029-01"},
            {"instrument": "i_bond", "purchased": "2024-01"},
        )
        for holding in holdings:
            with self.subTest(holding["instrument"]):
                bought = {"kind": "fixed_income", "id": "held", "face": 100, "rate_pct": 4, **holding}
                alex = person(
                    "alex",
                    [{"kind": "roth_ira", "id": "roth"}, bought],
                    ({"account": "roth", "amount_annual": 6000}, {"account": "held", "amount_annual": 3000}),
                )
                sam = person(
                    "sam", [{"kind": "roth_ira", "id": "roth2"}], ({"account": "roth2", "amount_annual": 6000},)
                )
                household = model(alex, sam, relationships={"marriages": [{"spouses": ["alex", "sam"]}]})
                household.run()
                entries = household.ledger.for_year(2026)
                self.assertAlmostEqual(sum(e.amount for e in entries if e.kind == "contribution"), 12_000)
                into_holding = [
                    e.amount for e in entries if e.kind == "transfer" and "FixedIncome" in str(e.to_account)
                ]
                self.assertAlmostEqual(sum(into_holding), 3_000)


class TestSavedLater(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")

    def saved(self, one: dict, months: int) -> HouseholdSpec:
        household = model(one)
        for _ in range(months):
            household.step()
        spec = spec_from_model(household)
        build_model(spec).run()
        return spec

    def test_a_stated_pension_of_the_present_employer_after_a_year_end(self):
        pension = {"kind": "pension", "id": "pension", "company": "Example Co", "vesting_years": 5, "start_age": 65}
        spec = self.saved(person("alex", [{**pension, "benefit_annual": 30000}]), 12)
        (written,) = [a for a in spec.people[0].accounts if a.kind == "pension"]
        self.assertEqual(written.benefit_annual, 30000)
        self.assertIsNone(written.final_salary_annual)

    def test_a_401k_after_its_job_has_ended(self):
        """Alex retires at 60, in 2027. The plan is saved as an old employer's: no job, and nothing going in."""
        plan = {"kind": "401k", "id": "plan", "job": "alex_job", "pretax_contrib_pct": 5}
        spec = self.saved(person("alex", [{**plan, "match_tiers": [{"match_pct": 100, "up_to_pay_pct": 4}]}]), 36)
        (written,) = [a for a in spec.people[0].accounts if a.kind == "401k"]
        self.assertIsNone(written.job)
        self.assertEqual(written.pretax_contrib_pct, 0)
        self.assertFalse(written.match_tiers)


if __name__ == "__main__":
    unittest.main()
