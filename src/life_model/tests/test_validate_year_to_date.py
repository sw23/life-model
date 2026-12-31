# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the validator refuses, or warns of, in what a household says of the time before its start: contradictions in a year
under way, dates after the start, countries and settings there are none of. Whatever it accepts can be built and run."""

import unittest
import warnings
from typing import Any

from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from .saved_household_helpers import bank, event, household, job, person

W4 = {"withholding": "w4_default"}
#: Half a year of 120,000 with 15% deferred.
STUB = {"gross_pay": 60_000, "items": {"pretax": 9_000}}
WITHHELD = {"employer": "Example Analytics", "federal": 6_000, "social_security": 3_720, "medicare": 870}
PLAN = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 50_000, "pretax_contrib_pct": 15, "growth_pct": 5}


def worker(stub: Any = STUB, *, start: str = "2026-07", accounts: tuple = (), **fields: Any) -> dict:
    paid = job(120_000, payroll=W4, **({} if stub is None else {"year_to_date": stub}))
    john = person("John", "1984-06", [bank(), PLAN, *accounts], jobs=[paid], **fields) | {"age": 42}
    spec = household(john, end=2027, state="CA")
    spec["meta"]["start"] = start
    return spec


def found(spec: dict) -> dict[str, str]:
    """The level of each finding of ``spec``, by its code."""
    return {finding.code: finding.level for finding in validate_spec(HouseholdSpec.model_validate(spec))}


class Case(unittest.TestCase):
    def assert_found(self, level: str, code: str, spec: dict) -> None:
        self.assertEqual(found(spec).get(code), level, f"{code} in {found(spec)}")


class TestAYearUnderWay(Case):
    def test_a_pay_stub_and_a_statement_are_accepted(self):
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 9_000, "year_to_date": {"contributed": {2: 3_000}}}
        block = {"income": [{"type": "interest", "amount": 500, "item": "cash"}], "us": {"withheld": [WITHHELD]}}
        spec = worker(accounts=(ira,), year_to_date=block)
        spec["people"][0]["accounts"][0]["id"] = "cash"
        errors = [one for one in validate_spec(HouseholdSpec.model_validate(spec)) if one.level == "error"]
        self.assertEqual(errors, [])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            build_model(HouseholdSpec.model_validate(spec)).run()

    def test_taxes(self):
        def paid(**block) -> dict:
            return worker(year_to_date={"us": block})

        self.assert_found(
            "error", "withheld_without_wages", worker(None, year_to_date={"us": {"withheld": [WITHHELD]}})
        )
        misspelt = WITHHELD | {"employer": "Example Analitics"}
        self.assert_found("error", "withheld_by_unknown_employer", paid(withheld=[misspelt]))
        self.assertNotIn("withheld_by_unknown_employer", found(paid(withheld=[WITHHELD, misspelt])))
        self.assert_found("error", "duplicate_entry", paid(withheld=[WITHHELD, WITHHELD]))
        over = paid(withheld=[WITHHELD], additional_medicare_withheld=900)
        self.assert_found("error", "additional_over_medicare", over)
        self.assert_found("error", "estimate_after_the_start", paid(estimated_payments={3: 9_000}))
        self.assert_found("error", "estimate_after_the_start", paid(estimated_payments={4: 9_000}))
        self.assertNotIn("estimate_after_the_start", found(paid(estimated_payments={1: 9_000, 2: 9_000})))

    def test_limits(self):
        self.assert_found("warning", "contributed_over_limit", worker(STUB | {"items": {"pretax": 25_000}}))
        self.assertNotIn("contributed_over_limit", found(worker(STUB | {"items": {"pretax": 24_500}})))
        less = worker(year_to_date={"us": {"elective_deferrals": 5_000}})
        self.assert_found("error", "deferrals_below_pay_stubs", less)
        for kind, amount, over in (("traditional_ira", 7_500, 7_600), ("hsa", 4_400, 4_500)):
            for given, expected in ((amount, None), (over, "warning")):
                account = {"kind": kind, "id": "it", "balance": 9_000, "year_to_date": {"contributed": given}}
                with self.subTest(kind=kind, contributed=given):
                    self.assertEqual(found(worker(accounts=(account,))).get("contributed_over_limit"), expected)

    def test_a_pay_stub(self):
        self.assert_found("error", "unknown_pay_item", worker(STUB | {"items": {"401k": 9_000}}))
        self.assert_found("error", "pay_stub_over_gross", worker(STUB | {"bonus": 70_000}))
        self.assert_found("error", "pay_stub_over_gross", worker(STUB | {"items": {"pretax": 61_000}}))
        self.assertNotIn("pay_stub_over_gross", found(worker(STUB | {"items": {"match": 61_000}})))
        wages = [{"type": "wages", "amount": 70_000, "item": "job"}]
        self.assert_found("error", "wages_over_gross_pay", worker(year_to_date={"income": wages}))
        self.assert_found("warning", "wages_without_pay_stub", worker(None, year_to_date={"income": wages}))

    def test_months(self):
        july = [{"type": "interest", "month": 7, "amount": 100}]
        self.assert_found("error", "year_to_date_month", worker(year_to_date={"income": july}))
        ira = {"kind": "roth_ira", "id": "ira", "balance": 9_000}
        for month, refused in ((6, False), (7, True), (9, True)):
            spec = worker(accounts=(ira | {"year_to_date": {"contributed": {month: 1_000}}},))
            with self.subTest(month=month):
                self.assertEqual("year_to_date_month" in found(spec), refused)
        sold = {"homes_sold": [{"month": 8, "property_tax_paid": 1_000}]}
        self.assert_found("error", "year_to_date_month", worker(year_to_date=sold))

    def test_contribution_plans(self):
        def saving(contributed: "float | None", plan: "dict | None" = None, source: str = "bank") -> dict:
            block = {} if contributed is None else {"year_to_date": {"contributed": contributed}}
            ira = {"kind": "traditional_ira", "id": "ira", "balance": 9_000, **block}
            plans = [{"account": "ira", "amount_annual": 6_000, "source": source}]
            plans[0] |= {} if plan is None else {"year_to_date": plan}
            return worker(accounts=(ira,), contribution_plans=plans)

        self.assert_found("warning", "plan_year_to_date_missing", saving(None))
        self.assertNotIn("plan_year_to_date_missing", found(saving(3_000)))
        self.assertNotIn("plan_year_to_date_missing", found(saving(None, {"contributed": 0})))
        self.assert_found("error", "plan_over_account", saving(1_000, {"contributed": 3_000}))

    def test_a_withdrawal_without_income(self):
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 500_000, "year_to_date": {"minimum_paid": 9_000}}
        pat = person("Pat", "1950-03", [bank(), ira]) | {"age": 76}
        spec = household(pat, end=2027)
        spec["meta"]["start"] = "2026-07"
        self.assert_found("warning", "withdrawal_without_income", spec)

    def test_a_block_in_an_event(self):
        spec = worker(year_to_date={})
        blocks = {
            "change_job": {"new_job": job(50_000, id="next", year_to_date={"gross_pay": 1})},
            "add_account": {
                "account": {"kind": "roth_ira", "id": "x", "balance": 0, "year_to_date": {"contributed": 1}}
            },
        }
        for action, what in blocks.items():
            with self.subTest(action=action):
                spec["events"] = [event(action, "john", 2026, 9, **what)]
                self.assert_found("error", "year_to_date_in_event", spec)

    def test_somebody_who_died_has_nothing(self):
        spec = worker(year_to_date={})
        late = person("Jane", "1980-06") | {"age": 46, "spending": None}
        for fields, refused in (({"accounts": []}, False), ({}, True), ({"accounts": [], "jobs": [job(9)]}, True)):
            final = {"died": "2026-05", "settled_by": "john", "person": late | fields}
            spec["relationships"] = {"final_returns": [final]}
            with self.subTest(fields=fields):
                self.assertEqual("final_return_with_belongings" in found(spec), refused)


class TestBeforeTheStart(Case):
    def spec(self, *, economy: "dict | None" = None, **fields) -> dict:
        accounts = fields.pop("accounts", [bank()])
        extra = {} if economy is None else {"economy": economy}
        return household(person("Pat", "1955-03", accounts, **fields), end=2027, state="CA", **extra)

    def test_dates_after_the_start(self):
        def pension(**fields) -> dict:
            entry = {"program": "social_security", "claim_age": 67, "pia_override_monthly": 2_000, **fields}
            return self.spec(public_pensions=[entry])

        def policy(**fields) -> dict:
            return self.spec(insurance=[{"premium_annual": 900, "coverage_amount": 1_000, **fields}])

        claim = {"benefit_monthly": 500, "paid_from": "2031-01"}
        refused = {
            "main_home_sold_in": self.spec(main_home_sold_in="2030-01"),
            "cost_tables_year": self.spec(economy={"cost_tables_year": 2030}),
            "earlier_years": self.spec(economy={"earlier_years": {"inflation_pct": {2027: 9.0}}}),
            "returns": self.spec(tax_history={"returns": [{"year": 2026, "agi": 1}]}),
            "charitable_gifts": self.spec(tax_history={"charitable_gifts": [{"year": 2031, "cash": 5}]}),
            "last_excluded_home_sale": self.spec(tax_history={"last_excluded_home_sale": "2027-03"}),
            "began_in": policy(kind="auto", began_in=2030),
            "claim": policy(kind="disability", claim=claim),
            "benefit_start": pension(benefit_start="2030-01"),
            "months_charged": pension(months_charged={2030: [1]}),
            "grace_year": pension(grace_year=2030),
        }
        for name, spec in refused.items():
            with self.subTest(field=name):
                self.assert_found("error", "after_the_start", spec)

    def test_dates_by_the_start_are_accepted(self):
        accepted = self.spec(
            main_home_sold_in="2025-08",
            economy={"cost_tables_year": 2024, "earlier_years": {"inflation_pct": {2025: 2.7}}},
            tax_history={"returns": [{"year": 2025, "agi": 1}, {"year": 2024, "agi": 1}]},
            insurance=[{"kind": "auto", "premium_annual": 900, "coverage_amount": 1_000, "began_in": 2019}],
        )
        self.assertNotIn("after_the_start", found(accepted))

    def test_tax_balances(self):
        def owed(*balances: dict) -> dict:
            return self.spec(tax_balances=list(balances))

        self.assert_found("error", "unknown_country", owed({"country": "FR", "due": 5}))
        self.assert_found("error", "missing_fx_pair", owed({"country": "CA", "due": 5}))
        self.assert_found("error", "due_and_refund", owed({"country": "US", "due": 5, "refund": 7}))
        self.assert_found("error", "duplicate_entry", owed({"country": "US", "due": 5}, {"country": "US", "due": 5}))
        self.assertNotIn("error", found(owed({"country": "US", "due": 5})).values())

    def test_two_returns_of_one_year(self):
        filed = [{"year": 2025, "agi": 1}, {"year": 2025, "agi": 100_000}]
        self.assert_found("error", "duplicate_entry", self.spec(tax_history={"returns": filed}))

    def test_january_estimate_after_january(self):
        spec = self.spec(tax_history={"january_estimate": 2_000})
        self.assertNotIn("january_estimate_after_january", found(spec))
        spec["meta"]["start"] = "2026-02"
        self.assert_found("warning", "january_estimate_after_january", spec)

    def test_a_setting_of_care(self):
        for setting, refused in (("nursing_home", False), ("spa", True)):
            care = {"long_term_care": True, "care": {"setting": setting, "months_left": 3}}
            with self.subTest(setting=setting):
                self.assertEqual("unknown_care_setting" in found(self.spec(healthcare=care)), refused)

    def test_a_match_not_vested(self):
        plan = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 1_000, "unvested_match": 5_000}
        spec = self.spec(accounts=[bank(), plan], jobs=[job(50_000)], retire=80)
        self.assert_found("error", "unvested_over_balance", spec)


if __name__ == "__main__":
    unittest.main()
