# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The smallest household that gives each of some validator findings: its code, its level and its path."""

import unittest

from .. import api
from .ontario_households import ontario
from .spec_helpers import minimal

HSA = {"kind": "hsa", "id": "hsa", "balance": 1000}


def _job(**payroll) -> list[dict]:
    return [{"id": "job", "company": "Co", "salary_annual": 80000, "raise_pct": "economy", "payroll": payroll}]


class TestCodes(unittest.TestCase):
    def assert_finding(self, spec: dict, code: str, level: str, path: str) -> None:
        found = [(f.code, f.level, f.path) for f in api.validate(spec)]
        self.assertIn((code, level, path), found)
        self.assertEqual([c for c, _, _ in found].count(code), 1)

    def test_a_household_without_the_mistake_has_none_of_them(self):
        self.assertEqual([f.code for f in api.validate(minimal()) if f.level == "error"], [])

    # --- Errors ---

    def test_hsa_employer_twice(self):
        spec = minimal(jobs=_job(hsa_employer_annual=500))
        spec["people"][0]["accounts"].append({**HSA, "employer_contribution_annual": 500})
        self.assert_finding(spec, "hsa_employer_twice", "error", "people[0].accounts[1].employer_contribution_annual")

    def test_payroll_hsa_without_hsa(self):
        for field in ("hsa_employee_annual", "hsa_employer_annual"):
            with self.subTest(field=field):
                spec = minimal(jobs=_job(**{field: 500}))
                self.assert_finding(spec, "payroll_hsa_without_hsa", "error", "people[0].jobs[0].payroll")

    def test_only_reserve_banks(self):
        spec = minimal(accounts=[{"kind": "bank", "balance": 20000, "reserve": True}])
        self.assert_finding(spec, "only_reserve_banks", "error", "people[0].accounts")

    def test_standalone_401k_contributions(self):
        for terms, path in (
            ({"pretax_contrib_pct": 5}, "people[0].accounts[1].job"),
            ({"match_tiers": [{"match_pct": 50, "up_to_pay_pct": 6}]}, "people[0].accounts[1].match_tiers"),
        ):
            with self.subTest(path=path):
                spec = minimal()
                spec["people"][0]["accounts"].append({"kind": "401k", "pretax_balance": 1000, **terms})
                self.assert_finding(spec, "standalone_401k_contributions", "error", path)

    # --- Warnings ---

    def test_estimated_payments_suggested(self):
        spec = minimal()
        spec["actuals"] = {2026: {"documents": [{"form": "1040", "lines": {"26": 4000}}]}}
        self.assert_finding(spec, "estimated_payments_suggested", "warning", "actuals.2026")

    def test_fsa_over_limit(self):
        spec = minimal(jobs=_job(fsa_annual=50000))
        self.assert_finding(spec, "fsa_over_limit", "warning", "people[0].jobs[0].payroll.fsa_annual")

    def test_contribution_plan_never_runs(self):
        for last in ({"end": 2024}, {"until_age": 35}):
            with self.subTest(last=last):
                plan = {"account": "ira", "amount_annual": 1000, "source": "bank", **last}
                spec = minimal(contribution_plans=[plan])
                spec["people"][0]["accounts"].append({"kind": "roth_ira", "id": "ira", "balance": 0})
                path = f"people[0].contribution_plans[0].{next(iter(last))}"
                self.assert_finding(spec, "contribution_plan_never_runs", "warning", path)

    def test_spousal_contributor_not_modeled(self):
        spec = ontario()
        pat = spec["people"][0]
        pat["accounts"].append({"kind": "spousal_rrsp", "id": "spousal", "country": "CA", "balance": 0})
        pat["contribution_plans"] = [{"account": "spousal", "amount_annual": 1000, "source": "bank"}]
        self.assert_finding(spec, "spousal_contributor_not_modeled", "warning", "people[0].contribution_plans[0]")

    def test_municipal_tax_not_in_closing_cash(self):
        spec = ontario()
        spec["events"] = [
            {
                "person": "pat",
                "action": "buy_home",
                "at": {"year": 2027, "month": 5},
                "home": {"kind": "home", "name": "Condo", "purchase_price": 500000, "expenses": {}},
                "canada": {"municipality": "Toronto"},
                "cash_funding": {
                    "cash_floor": 5000,
                    "closing_costs": 2000,
                    "minimum_down_payment": 25000,
                    "mortgage_limit": 475000,
                    "rate_pct": 4,
                    "term_years": 25,
                },
            }
        ]
        self.assert_finding(spec, "municipal_tax_not_in_closing_cash", "warning", "events[0].cash_funding")


if __name__ == "__main__":
    unittest.main()
