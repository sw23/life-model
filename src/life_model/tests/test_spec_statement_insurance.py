# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Statement-entered insurance, benefits and spending in the household spec: existing policies, annuities
and pensions, health and disability insurance, Social Security statement fields and the spending model
(validate, build, extract, run)."""

import unittest

from ..spec import build_model, dumps, spec_from_model, validate_spec
from ..spec.builder import canonical
from ..spec.validate import ERROR
from .spec_helpers import fixture_config, minimal, spec_of


def _codes(findings, level=None):
    return [(f.code, f.path) for f in findings if level is None or f.level == level]


def _rich() -> dict:
    data = minimal()
    data["meta"]["end_year"] = 2030
    alex = data["people"][0]
    alex["accounts"][0]["balance"] = 300000
    alex["spending"] = {
        "amount_annual": 20000,
        "growth_pct": "economy",
        "categories": {
            "groceries": {"amount_monthly": 700},
            "travel": {"amount_annual": 5000, "essential": False, "start_year": 2027, "end_year": 2029},
        },
        "schedule": [[75, 80]],
    }
    alex["accounts"] += [
        {"kind": "traditional_ira", "id": "ira", "balance": 50000, "growth_pct": "economy"},
        {
            "kind": "pension",
            "company": "Co",
            "vesting_years": 5,
            "benefit_annual": 0,
            "benefit_multiplier_pct": 1.5,
            "salary_history_annual": {2022: 70000, 2023: 75000, 2024: 80000, 2025: 82000},
            "final_average_years": 3,
            "normal_retirement_age": 65,
            "early_retirement_reduction_pct": 5,
            "start_age": 62,
            "employee_basis": 10000,
        },
        {
            "kind": "annuity",
            "annuity_type": "immediate",
            "payout_monthly": 900,
            "basis": 90000,
            "purchase_year": 2022,
            "in_payout": True,
        },
    ]
    alex["insurance"] = [
        {
            "kind": "life",
            "policy": "whole",
            "death_benefit": 250000,
            "premium_monthly": 150,
            "issue_year": 2015,
            "cash_value": 20000,
            "loan_balance": 5000,
        },
        {
            "kind": "health",
            "premium_annual": 6000,
            "coverage_amount": 1000000,
            "deductible": 1500,
            "oop_max_annual": 6000,
            "coinsurance_pct": 20,
        },
        {
            "kind": "disability",
            "premium_annual": 900,
            "coverage_amount": 0,
            "benefit_pct": 60,
            "benefit_max_monthly": 6000,
        },
    ]
    alex["healthcare"] = {"medical_costs_annual": 9000}
    alex["children"] = [{"name": "Kid", "birth_year": 2018, "cost_override_annual": 14000}]
    alex["public_pensions"] = [{"program": "social_security", "claim_age": 67, "pia_override_monthly": 2400}]
    return data


class TestStatementInsuranceSpec(unittest.TestCase):
    def test_validates_builds_round_trips_and_conserves(self):
        data = _rich()
        self.assertEqual(_codes(validate_spec(data, config=fixture_config()), ERROR), [])
        spec = spec_of(data)
        model = build_model(spec, config=fixture_config())
        self.assertEqual(dumps(spec_from_model(model)), dumps(canonical(spec)))
        model.checks = "strict"
        model.run()

    def _resumed(self, months, spouse=False, **plan):
        """A pension after ``months``, and the same one a month after the household was saved and loaded."""
        data = minimal()
        data["meta"]["end_year"] = 2040
        alex = data["people"][0]
        alex.update(age=62, birth="1964-01", retirement_age=60, jobs=[], accounts=alex["accounts"][:1])
        pension = {"kind": "pension", "company": "Co", "vesting_years": 5, "benefit_annual": 24000, "start_age": 62}
        alex["accounts"].append({**pension, **plan})
        if spouse:
            alex.update(mortality="fixed_age", death_age=64)
            sam = {**alex, "id": "sam", "name": "Sam", "birth": "1966-01", "age": 60, "accounts": alex["accounts"][:1]}
            data["people"].append({k: v for k, v in sam.items() if k not in ("mortality", "death_age")})
            data["relationships"] = {"marriages": [{"spouses": ["alex", "sam"]}]}
        model = build_model(spec_of(data), config=fixture_config())
        for _ in range(months):
            model.step()
        again = build_model(spec_from_model(model), config=fixture_config())
        model.step()
        again.step()
        return [run.registries.pensions.get_all_items() for run in (model, again)]

    def test_a_pension_in_pay_is_paid_the_same_after_a_save(self):
        early = {"normal_retirement_age": 65, "early_retirement_reduction_pct": 6}
        for plan in (
            early,
            {**early, "cola_pct": 2},
            {"benefit_annual": 0, "benefit_multiplier_pct": 1.5, "final_salary_annual": 80000, "years_of_service": 20}
            | {**early, "cola_pct": 2},
            {**early, "survivor_pct": 50, "survivor_reduction_pct": "actuarial", "spouse": True},
        ):
            for months in (14, 40):  # with the spouse: before and after the death
                with self.subTest(plan=plan, months=months):
                    (kept,), (loaded,) = self._resumed(months, **plan)
                    self.assertGreater(kept.get_annual_benefit(), 0)
                    self.assertAlmostEqual(loaded.get_annual_benefit(), kept.get_annual_benefit(), places=6)

    def test_a_lump_sum_is_not_paid_again_after_a_save(self):
        (kept,), loaded = self._resumed(14, lump_sum_option=True, lump_sum_amount=300000)
        self.assertTrue(kept.paid_out)
        self.assertEqual(loaded, [])

    def test_disability_event_starts_the_benefit(self):
        data = _rich()
        data["events"] = [{"at": {"year": 2027, "month": 3}, "person": "alex", "action": "disability"}]
        model = build_model(spec_of(data), config=fixture_config())
        model.checks = "strict"
        result = model.run()
        coverage = next(
            p.coverage
            for p in model.registries.general_insurance_policies.get_all_items()
            if p.insurance_type.name == "DISABILITY"
        )
        self.assertIsNotNone(coverage.claim)
        self.assertGreater(coverage.benefits_paid, 0)
        self.assertTrue(all(job.retired for job in model.household.people["alex"].jobs))
        self.assertGreater(len(result.events), 0)

    def test_rollover_must_name_an_ira_and_qualified_has_no_basis(self):
        data = _rich()
        pension = data["people"][0]["accounts"][2]
        pension.update({"lump_sum_option": True, "rollover_account": "nope"})
        data["people"][0]["accounts"][3].update({"qualified": True})
        codes = _codes(validate_spec(data), ERROR)
        self.assertIn(("unknown_reference", "people[0].accounts[2].rollover_account"), codes)
        self.assertIn(("invalid", "people[0].accounts[3].basis"), codes)

    def test_fra_warning_for_births_before_1960(self):
        data = minimal(age=68)
        data["people"][0]["jobs"] = []
        data["people"][0]["retirement_age"] = 65
        data["people"][0]["public_pensions"] = [
            {"program": "social_security", "claim_age": 70, "pia_override_monthly": 2000}
        ]
        self.assertIn("ss_fra_by_birth_year", [code for code, _ in _codes(validate_spec(data))])
        data["people"][0]["public_pensions"][0]["fra_from_birth_year"] = True
        self.assertNotIn("ss_fra_by_birth_year", [code for code, _ in _codes(validate_spec(data))])

    def test_pia_override_excludes_a_synthesized_record(self):
        # The statement's earnings_history is allowed with the override (it scales the override for the years
        # not worked); a synthesized record is exclusive with it.
        data = minimal()
        data["people"][0]["public_pensions"] = [
            {"program": "social_security", "pia_override_monthly": 2000, "earnings_history": {2020: 1}}
        ]
        spec_of(data)
        data["people"][0]["public_pensions"] = [
            {"program": "social_security", "pia_override_monthly": 2000, "assumed_career_start_age": 22}
        ]
        with self.assertRaises(ValueError):
            spec_of(data)


if __name__ == "__main__":
    unittest.main()
