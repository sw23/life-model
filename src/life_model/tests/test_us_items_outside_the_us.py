# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The validator refuses the U.S. items of somebody they can do nothing right for, and what a run cannot do.

The pre-tax items of ``jobs[].payroll`` are the U.S. cafeteria plan's (IRC §125, §129, §132(f)): the CRA's payroll formulas (T4127, factor A)
take no health premium or flexible spending account off a Canadian salary."""

import unittest

import yaml

from ..spec import loads
from ..spec.validate import validate_spec
from .stub_countries import register_stub_countries
from .test_ca_payroll import employee
from .test_ca_us_citizen_december_sale import citizen

ITEMS = {"health_premium_monthly": 200, "dependent_care_fsa_annual": 3000, "fsa_annual": 500, "commuter_monthly": 50}
RAP = {"kind": "student", "id": "loan", "balance": 20000, "original_amount": 20000, "rate_pct": 5, "term_years": 10}
RAP |= {"loan_type": "federal_unsubsidized", "repayment_plan": "repayment_assistance_plan"}


def resident(country: str = "CA", **person) -> dict:
    spec = employee(**person)
    if country != "CA":
        spec["meta"] |= {"default_country": country}
        spec["people"][0]["residency"] = [{"country": country}]
    return spec


def refused(spec: dict) -> "list[tuple[str, str]]":
    return [(f.path, f.code) for f in validate_spec(loads(yaml.safe_dump(spec))) if f.level == "error"]


class TestPayStubs(unittest.TestCase):
    def with_payroll(self, payroll: dict, country: str = "CA", **job) -> "list[tuple[str, str]]":
        spec = resident(country)
        spec["people"][0]["jobs"][0] |= {"payroll": payroll, **job}
        return refused(spec)

    def test_each_item_of_a_canadian_job(self):
        for name, value in {**ITEMS, "withholding": "w4_default"}.items():
            with self.subTest(item=name):
                path = f"people[0].jobs[0].payroll.{name}"
                self.assertEqual(self.with_payroll({name: value}), [(path, "us_payroll_abroad")])

    def test_several_items(self):
        self.assertEqual(self.with_payroll(ITEMS), [("people[0].jobs[0].payroll", "us_payroll_abroad")])

    def test_an_empty_block(self):
        self.assertEqual(self.with_payroll({"health_premium_monthly": 0}), [])

    def test_a_job_in_the_us(self):
        self.assertEqual(self.with_payroll({**ITEMS, "withholding": "w4_default"}, "US"), [])

    def test_a_job_abroad_of_a_us_resident(self):
        """The U.S. withholds from whoever lives there; the pay itself has no U.S. pre-tax item."""
        register_stub_countries(self)
        spec = resident("US")
        spec["economy"] = {"currencies": {"ZZD": {}}, "fx": {"pairs": {"USD/ZZD": {"mode": "fixed", "rate": 2}}}}
        job = spec["people"][0]["jobs"][0]
        job |= {"country": "ZZ", "remote_from": ["US"], "payroll": {"withholding": "w4_default"}}
        self.assertNotIn("us_payroll_abroad", [code for _, code in refused(spec)])
        job["payroll"]["health_premium_monthly"] = 200
        self.assertIn(("people[0].jobs[0].payroll.health_premium_monthly", "us_payroll_abroad"), refused(spec))

    def test_a_job_of_an_event(self):
        spec = resident()
        new = {**spec["people"][0]["jobs"][0], "id": "next", "payroll": {"commuter_monthly": 50}}
        spec["events"] = [{"action": "change_job", "person": "pat", "at": {"year": 2026, "month": 6}, "new_job": new}]
        self.assertEqual(refused(spec), [("events[0].new_job.payroll.commuter_monthly", "us_payroll_abroad")])


class TestRothConversions(unittest.TestCase):
    def test_of_a_canadian(self):
        spec = resident(roth_conversion={"amount_annual": 1000})
        self.assertEqual(refused(spec), [("people[0].roth_conversion", "no_us_account")])
        spec = resident()
        spec["events"] = [
            {"action": "convert_to_roth", "person": "pat", "at": {"year": 2026, "month": 6}, "amount": 1000}
        ]
        self.assertEqual(refused(spec), [("events[0]", "no_us_account")])

    def test_of_a_us_resident(self):
        self.assertEqual(refused(resident("US", roth_conversion={"amount_annual": 1000})), [])


class TestWhatARunCannotDo(unittest.TestCase):
    def test_an_expatriation(self):
        for spec in (resident("US"), citizen()):
            spec["events"] = [{"action": "expatriate", "person": "pat", "at": {"year": 2026}}]
            self.assertEqual(refused(spec), [("events[0]", "expatriation_not_modeled")])

    def test_a_repayment_assistance_plan_outside_the_us(self):
        """The payment is a share of the U.S. adjusted gross income (20 USC §1087e(q)); Canada's system reports no such measure."""
        self.assertEqual(refused(resident("US", debts=[RAP])), [])
        for spec in (resident(debts=[RAP]), {**citizen(), "events": []}):
            spec["people"][0]["debts"] = [RAP]
            self.assertEqual(refused(spec), [("people[0].debts[0].repayment_plan", "rap_needs_adjusted_income")])

    def test_a_country_that_reports_an_adjusted_income(self):
        register_stub_countries(self)
        spec = resident("ZZ", debts=[RAP])
        self.assertNotIn("rap_needs_adjusted_income", [code for _, code in refused(spec)])
        spec = resident("ZY", debts=[RAP])
        self.assertIn("rap_needs_adjusted_income", [code for _, code in refused(spec)])


if __name__ == "__main__":
    unittest.main()
