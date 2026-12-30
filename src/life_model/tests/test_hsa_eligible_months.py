# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The HSA limit is prorated by the months of HDHP coverage (IRC §223(b)(2); Form 8889, line 3 worksheet): a twelfth
of the year's self-only or family limit for each month covered, and a twelfth of the age-55 catch-up (line 7). The
last-month rule is not modelled (the engine has no testing period). Without a coverage window the HSA is covered
every month. Dollar amounts use the frozen fixture config: 4,000 self-only, 8,000 family, 1,000 catch-up
from 55."""

import copy
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.agents.hsa import HealthSavingsAccount, HSAType
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..spec import ERROR, HouseholdSpec, build_model, spec_from_model, to_data, validate_spec
from .spec_helpers import fixture_config, minimal


def _owner(age=40, year=2026):
    model = LifeModel(start_year=year, end_year=year, config=fixture_config(), checks="strict")
    person = Person(Family(model), "Sam", age=age, retirement_age=65, spending=Spending(model, 0))
    BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
    return model, person


class TestEligibleMonths(unittest.TestCase):
    def test_covered_all_year_keeps_the_whole_limit(self):
        _, person = _owner()
        self.assertEqual(HealthSavingsAccount(person).annual_contribution_limit(), 4000)

    def test_coverage_from_july_is_half_the_limit(self):
        _, person = _owner()
        hsa = HealthSavingsAccount(person, hdhp_start=(2026, 7))
        self.assertEqual(hsa.eligible_months(2026), 6)
        self.assertAlmostEqual(hsa.annual_contribution_limit(), 2000)
        self.assertEqual(hsa.eligible_months(2027), 12)

    def test_coverage_ending_in_march_is_a_quarter(self):
        _, person = _owner()
        hsa = HealthSavingsAccount(person, hsa_type=HSAType.FAMILY, hdhp_end=(2026, 3))
        self.assertAlmostEqual(hsa.annual_contribution_limit(), 2000)
        self.assertEqual(hsa.eligible_months(2027), 0)

    def test_the_catch_up_is_prorated_too(self):
        _, person = _owner(age=56)
        hsa = HealthSavingsAccount(person, hdhp_start=(2026, 4))
        self.assertAlmostEqual(hsa.annual_contribution_limit(), (4000 + 1000) * 9 / 12)

    def test_a_max_plan_reaches_the_prorated_limit_and_the_checker_agrees(self):
        model, person = _owner()
        hsa = HealthSavingsAccount(person, hdhp_start=(2026, 7), growth_pct=0)
        person.add_contribution_plan(ContributionPlan(hsa, amount_annual="max", source="bank"))
        model.run()  # strict
        self.assertAlmostEqual(hsa.balance, 2000, places=2)
        self.assertEqual(check_model(model), [])

    def test_the_checker_refuses_more_than_the_prorated_limit(self):
        model, person = _owner()
        model.checks = "off"
        # The override allows the whole 4,000; the law allows half for six months of coverage.
        hsa = HealthSavingsAccount(person, hdhp_start=(2026, 7), contribution_limit_annual=4000, growth_pct=0)
        person.add_contribution_plan(ContributionPlan(hsa, amount_annual=4000, source="bank"))
        model.run()
        self.assertAlmostEqual(hsa.balance, 4000, places=2)
        self.assertIn("contribution_limits", [v.invariant for v in check_model(model)])

    def test_end_before_start_is_refused(self):
        _, person = _owner()
        with self.assertRaises(ValueError):
            HealthSavingsAccount(person, hdhp_start=(2026, 7), hdhp_end=(2026, 6))


class TestSpecField(unittest.TestCase):
    def _data(self, **hsa):
        return minimal(accounts=[{"kind": "bank", "balance": 20000}, {"kind": "hsa", "id": "hsa", **hsa}])

    def test_the_window_builds_and_round_trips(self):
        data = self._data(hdhp_start="2026-07", hdhp_end="2028-12")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), config=fixture_config())
        hsa = model.household.items["hsa"]
        self.assertEqual(hsa.eligible_months(2026), 6)
        self.assertEqual(hsa.eligible_months(2029), 0)
        account = next(a for a in to_data(spec_from_model(model))["people"][0]["accounts"] if a["kind"] == "hsa")
        self.assertEqual((account["hdhp_start"], account["hdhp_end"]), ("2026-07", "2028-12"))

    def test_without_a_window_the_spec_is_unchanged(self):
        data = self._data()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(copy.deepcopy(data)), config=fixture_config())
        account = next(a for a in to_data(spec_from_model(model))["people"][0]["accounts"] if a["kind"] == "hsa")
        self.assertNotIn("hdhp_start", account)
        self.assertNotIn("hdhp_end", account)

    def test_end_before_start_is_a_validation_error(self):
        data = self._data(hdhp_start="2027-07", hdhp_end="2027-06")
        findings = validate_spec(data, config=fixture_config())
        found = [f for f in findings if f.level == ERROR and f.path.endswith("hdhp_end")]
        self.assertTrue(any("before it starts" in f.message for f in found), findings)


if __name__ == "__main__":
    unittest.main()
