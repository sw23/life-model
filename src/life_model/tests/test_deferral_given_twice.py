# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A 401(k) deferral has one place in a household spec: the account's own percent of pay, or a contribution plan into the same
bucket (pre-tax, Roth, after-tax), which would take the place of the percent for the whole run."""

import unittest

from ..spec import build_model, spec_from_model, to_data
from ..spec.validate import validate_spec
from .spec_helpers import minimal, spec_of

BUCKETS = ("pretax", "roth", "after_tax")
JOB = {"id": "job", "company": "Co", "salary_annual": 80000, "raise_pct": "economy"}


def _household(rates: dict, *plans: dict, **rest) -> dict:
    accounts = [{"kind": "bank", "balance": 20000}, {"kind": "401k", "id": "work", "job": "job", **rates}]
    into = [{"account": "work", "source": "payroll", **plan} for plan in plans]
    return {**minimal(jobs=[JOB], accounts=accounts, contribution_plans=into), **rest}


def _errors(data: dict) -> list:
    return [finding for finding in validate_spec(data) if finding.level == "error"]


class TestDeferralGivenTwice(unittest.TestCase):
    def test_a_plan_into_the_bucket_of_the_accounts_own_percent(self):
        amounts = ({"pay_pct": 10}, {"pay_pct": 5}, {"amount_annual": 3000}, {"max_out": True})
        windows = ({}, {"start": 2028}, {"end": 2027}, {"until_age": 42})
        for bucket in BUCKETS:
            for plan in (*amounts, *({"pay_pct": 10, **window} for window in windows)):
                with self.subTest(bucket=bucket, plan=plan):
                    (found,) = _errors(_household({f"{bucket}_contrib_pct": 5}, {**plan, "bucket": bucket}))
                    self.assertEqual(found.code, "deferral_twice")
                    self.assertEqual(found.path, f"people[0].accounts[1].{bucket}_contrib_pct")
                    self.assertIn("contribution_plans[0]", found.message)
                    self.assertIn(f"{bucket}_contrib_pct", found.fix)

    def test_a_plan_without_a_bucket_is_pre_tax(self):
        (found,) = _errors(_household({"pretax_contrib_pct": 5, "roth_contrib_pct": 5}, {"pay_pct": 10}))
        self.assertEqual((found.code, found.path), ("deferral_twice", "people[0].accounts[1].pretax_contrib_pct"))

    def test_different_buckets_go_together(self):
        for bucket in BUCKETS:
            for other in BUCKETS:
                if other != bucket:
                    with self.subTest(account=bucket, plan=other):
                        data = _household({f"{bucket}_contrib_pct": 5}, {"pay_pct": 10, "bucket": other})
                        self.assertEqual(_errors(data), [])

    def test_one_place_is_no_error(self):
        change = {
            "action": "change_contribution",
            "person": "alex",
            "at": {"year": 2028},
            "account": "work",
            "pay_pct": 9,
        }
        for data in (
            _household({"pretax_contrib_pct": 5}),
            _household({"pretax_contrib_pct": 0}, {"pay_pct": 10}),
            _household({"pretax_contrib_pct": 5}, events=[change]),
        ):
            self.assertEqual(_errors(data), [])

    def test_what_a_business_puts_in_its_owners_plan_is_not_a_deferral(self):
        business = {"kind": "self_employed", "id": "job", "business": "Example Consulting", "net_profit_annual": 90000}
        data = _household({"pretax_contrib_pct": 5}, {"profit_pct": 20})
        data["people"][0]["jobs"] = [business]
        del data["people"][0]["contribution_plans"][0]["source"]
        self.assertEqual(_errors(data), [])

    def test_a_saved_household_says_it_once(self):
        for bucket in BUCKETS:
            other = "roth" if bucket != "roth" else "pretax"
            for plan in ({"pay_pct": 10}, {"max_out": True}, {"pay_pct": 10, "start": 2028}):
                with self.subTest(bucket=bucket, plan=plan):
                    model = build_model(spec_of(_household({f"{other}_contrib_pct": 4}, {**plan, "bucket": bucket})))
                    for months in (0, 5):
                        for _ in range(months):
                            model.step()
                        written = to_data(spec_from_model(model))
                        self.assertEqual(_errors(written), [])
                        account = written["people"][0]["accounts"][1]
                        self.assertEqual(account[f"{other}_contrib_pct"], 4)
                        self.assertNotIn(f"{bucket}_contrib_pct", account)
                        self.assertEqual(written["people"][0]["contribution_plans"][0]["bucket"], bucket)

    def test_a_saved_household_goes_on_the_same(self):
        model = build_model(spec_of(_household({"roth_contrib_pct": 4}, {"max_out": True})))
        for _ in range(12):
            model.step()
        again = build_model(spec_from_model(model))
        for _ in range(12):
            model.step()
            again.step()
        held = [next(a for a in m.agents if type(a).__name__ == "Job401kAccount") for m in (model, again)]
        for bucket in ("pretax_balance", "roth_balance"):
            self.assertAlmostEqual(getattr(held[0], bucket), getattr(held[1], bucket), delta=1)


if __name__ == "__main__":
    unittest.main()
