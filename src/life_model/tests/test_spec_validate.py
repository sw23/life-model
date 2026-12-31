# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Household validator: every error and warning, on specs and on Python-built models."""

import copy
import tempfile
import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..config.scenarios import set_scenario_directory
from ..housing.apartment import Apartment
from ..jurisdiction import Jurisdiction
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import ERROR, WARNING, Finding, HouseholdSpec, build_model, load_example, validate_spec
from ..spec.schema import NYS_KEY
from ..spec.validate import not_yet_supported_findings
from ..work.job import Job, Salary
from .spec_helpers import minimal, not_yet_supported, spec_of


def codes(findings: list[Finding], level: str | None = None) -> list[str]:
    return [f.code for f in findings if level is None or f.level == level]


def _couple() -> dict:
    data = minimal()
    data["people"].append({**copy.deepcopy(data["people"][0]), "id": "bo", "name": "Bo"})
    data["people"][1]["jobs"][0]["id"] = "bo_job"
    data["relationships"] = {"marriages": [{"spouses": ["alex", "bo"]}]}
    return data


class TestImpossibleCorrelations(unittest.TestCase):
    """Three correlations that no series can have are an error, with the packaged ones the spec leaves in place."""

    def _findings(self, economy=None, scenario=None):
        data = minimal()
        if economy is not None:
            data["economy"] = economy
        if scenario is not None:
            data["meta"]["scenario"] = scenario
        return [f for f in validate_spec(data) if f.code == "impossible_correlations"]

    def _scenario_file(self, text: str) -> str:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        Path(directory.name, "stress.yaml").write_text(text, encoding="utf-8")
        set_scenario_directory(directory.name)
        self.addCleanup(set_scenario_directory, None)
        return "stress"

    def test_one_correlation_against_the_packaged_others(self):
        (finding,) = self._findings({"stochastic": {"equity_bond_correlation": 0.996}}, "stochastic")
        self.assertEqual((finding.level, finding.path), (ERROR, "economy.stochastic"))
        self.assertIn("equity_bond_correlation 0.996", finding.message)
        self.assertIn("equity_inflation_correlation -0.1 (packaged)", finding.message)
        self.assertIn("bond_inflation_correlation -0.2 (packaged)", finding.message)
        self.assertIn("from -0.9548 to 0.9948", finding.fix or "")

    def test_sets_that_hold_together_are_accepted(self):
        for stochastic in (
            {"equity_bond_correlation": 0.99},
            {"equity_bond_correlation": 1, "equity_inflation_correlation": 0, "bond_inflation_correlation": 0},
            {"equity_inflation_correlation": -0.7, "bond_inflation_correlation": -0.7},
            {"equity_vol_pct": 20},
        ):
            with self.subTest(stochastic=stochastic):
                economy = {"mode": "stochastic", "stochastic": stochastic}
                self.assertEqual(self._findings(economy), [])
                data = minimal()
                data["economy"] = economy
                build_model(HouseholdSpec.model_validate(data))

    def test_the_build_refuses_it_with_and_without_the_validator(self):
        data = minimal()
        data["economy"] = {"stochastic": {"equity_inflation_correlation": -0.75, "bond_inflation_correlation": -0.75}}
        spec = HouseholdSpec.model_validate(data)
        for check in (True, False):
            with self.subTest(check=check), self.assertRaisesRegex(ValueError, "cannot hold together"):
                build_model(spec, check=check)

    def test_another_currency(self):
        economy = {"currencies": {"CAD": {"stochastic": {"equity_bond_correlation": -0.96}}}}
        (finding,) = self._findings(economy)
        self.assertEqual(finding.path, "economy.currencies.CAD.stochastic")

    def test_the_scenarios_correlations_count(self):
        name = self._scenario_file("economy: {mode: stochastic, stochastic: {equity_inflation_correlation: 0.9}}\n")
        self.assertEqual(self._findings(scenario=name), [])
        (finding,) = self._findings({"stochastic": {"equity_bond_correlation": 0.9}}, name)
        self.assertEqual(finding.path, "economy.stochastic")
        self.assertIn("equity_inflation_correlation 0.9,", finding.message.replace(" and", ","))

    def test_an_impossible_scenario(self):
        name = self._scenario_file("economy: {stochastic: {equity_bond_correlation: 1.0}}\n")
        (finding,) = self._findings({"stochastic": {"bond_inflation_correlation": -0.1}}, name)
        self.assertEqual(finding.path, "meta.scenario")  # the scenario cannot be applied, whatever the spec adds
        name = self._scenario_file("economy: {stochastic: {equity_bond_correlation: 2.0}}\n")
        self.assertEqual(self._findings(scenario=name), [])  # out of range: the config's own error


class TestSpecErrors(unittest.TestCase):
    def test_minimal_spec_is_clean(self):
        self.assertEqual(validate_spec(minimal()), [])

    def test_schema_errors_become_findings(self):
        data = minimal()
        data["people"][0]["accounts"][0]["balance"] = -10
        findings = validate_spec(data)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].level, ERROR)
        self.assertEqual(findings[0].path, "people[0].accounts[0].balance")
        self.assertTrue(findings[0].code.startswith("schema."))
        self.assertEqual(codes(validate_spec('{"meta": {}}'))[:1], ["schema.missing"])

    def test_negative_debt_balance(self):
        data = minimal()
        data["people"][0]["debts"] = [{"kind": "credit_card", "credit_limit": 1000, "balance": -1}]
        self.assertTrue(all(f.level == ERROR for f in validate_spec(data)))
        self.assertEqual(validate_spec(data)[0].path, "people[0].debts[0].balance")

    def test_unknown_state(self):
        data = minimal(residency=[{"state": "ZZ"}])
        data["meta"]["default_state"] = "WY"  # no tax pack
        findings = validate_spec(data)
        self.assertEqual(codes(findings), ["unknown_state", "unknown_state"])
        self.assertEqual({f.path for f in findings}, {"meta.default_state", "people[0].residency[0].state"})

    def test_person_without_bank_account(self):
        self.assertEqual(codes(validate_spec(minimal(accounts=[]))), ["no_bank_account"])

    def test_event_before_start_year(self):
        data = _couple()
        data["relationships"] = {}
        data["events"] = [{"at": 2024, "person": "alex", "spouse": "bo", "action": "marry"}]
        findings = validate_spec(data)
        self.assertIn("event_before_start", codes(findings, ERROR))
        data["events"] = [{"at": {"age": 30}, "person": "alex", "action": "one_time_expense", "amount": 1}]
        self.assertIn("event_before_start", codes(validate_spec(data), ERROR))

    def test_retirement_age_below_age(self):
        self.assertEqual(codes(validate_spec(minimal(retirement_age=35))), ["retirement_before_age"])
        # A retiree without a job is fine.
        self.assertEqual(validate_spec(minimal(retirement_age=35, jobs=[])), [])

    def test_social_security_claim_below_62(self):
        data = minimal(
            retirement_age=55, public_pensions=[{"program": "social_security", "earnings_history": {2020: 1}}]
        )
        self.assertEqual(codes(validate_spec(data)), ["ss_claim_too_early"])
        data = minimal(public_pensions=[{"program": "social_security", "claim_age": 60}])
        self.assertEqual(codes(validate_spec(data)), ["ss_claim_too_early"])
        data = minimal(public_pensions=[{"program": "social_security", "claim_age": 67}])
        data["meta"]["end_year"] = 2070
        data["events"] = [{"at": {"age": 61}, "person": "alex", "action": "claim_social_security"}]
        self.assertEqual(codes(validate_spec(data)), ["ss_claim_too_early"])

    def test_social_security_earnings_before_1978(self):
        # Credits before 1978 were earned per calendar quarter, which a yearly earnings record does not give.
        ss = {
            "program": "social_security",
            "claim_age": 70,
            "fra_from_birth_year": True,
            "earnings_history": {1977: 9000, 1978: 10000},
        }
        data = minimal(age=70, jobs=[], public_pensions=[ss])
        findings = validate_spec(data)
        self.assertEqual(codes(findings), ["ss_earnings_before_1978"])
        self.assertEqual(findings[0].level, ERROR)
        self.assertEqual(findings[0].path, "people[0].public_pensions[0].earnings_history")
        self.assertIn("1977", findings[0].message)
        self.assertIn("1978", findings[0].fix)
        # The record from 1978 on is accepted, and the engine runs it.
        data = minimal(age=70, jobs=[], public_pensions=[{**ss, "earnings_history": {1978: 10000}}])
        self.assertEqual(validate_spec(data), [])
        build_model(spec_of(data), seed=1).run()

    def test_social_security_earnings_over_the_wage_base(self):
        ss = {"program": "social_security", "claim_age": 70, "fra_from_birth_year": True}
        history = {1995: 61_201, 1996: 62_700, 2015: 150_000, 2020: 150_000, 2021: 150_000}
        data = minimal(age=66, jobs=[], public_pensions=[{**ss, "earnings_history": history}])
        findings = validate_spec(data)
        self.assertEqual(codes(findings), ["ss_earnings_over_wage_base"])
        self.assertEqual(findings[0].level, WARNING)
        self.assertEqual(findings[0].path, "people[0].public_pensions[0].earnings_history")
        self.assertIn("1995 (61,201, limit 61,200)", findings[0].message)
        self.assertIn("and 1 more", findings[0].message)
        self.assertNotIn("1996", findings[0].message)

    def test_not_yet_supported_fields_and_kinds(self):
        data = minimal()
        data["people"][0]["birth"] = "1986-04"
        data["people"][0]["accounts"].append({"kind": "fixed_income", "instrument": "cd", "face": 10000, "rate_pct": 4})
        data["people"][0]["accounts"].append({"kind": "roth_ira", "id": "roth"})
        data["events"] = [
            {"at": 2027, "person": "alex", "action": "convert_to_roth", "amount": 1000},
            {"at": 2028, "person": "alex", "action": "divorce", "spouse": "alex"},
        ]
        data["meta"]["start"] = "2026-10"
        findings = [f for f in validate_spec(data) if f.code == "not_yet_supported"]
        # birth, meta.start, fixed income and Roth conversions are supported; divorce is rejected.
        self.assertEqual(codes(findings), ["not_yet_supported"])
        self.assertIn("not yet supported", findings[0].message.lower())
        self.assertIn("divorce", findings[0].message)

    def test_every_not_yet_supported_field_is_rejected(self):
        """Supporting a field means deleting its marker; until then setting it is an error."""
        from ..spec.docs import _models_in_order

        marked = [
            (model, name)
            for model in _models_in_order()
            for name, info in model.model_fields.items()
            if isinstance(info.json_schema_extra, dict) and NYS_KEY in info.json_schema_extra
        ]
        self.assertTrue(marked)  # shrinks as fields become supported
        spec = spec_of(not_yet_supported())
        self.assertEqual(codes(not_yet_supported_findings(spec)), ["not_yet_supported"])

    def test_standalone_401k(self):
        """A 401k without a job (an old employer's plan) is supported."""
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "401k", "pretax_balance": 1000})
        self.assertNotIn("not_yet_supported", codes(validate_spec(data)))

    def test_duplicate_ids_and_dangling_references(self):
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "brokerage", "id": "job"})
        data["people"][0]["accounts"].append({"kind": "401k", "job": "nope"})
        data["people"][0]["accounts"].append({"kind": "529", "beneficiary": "kid"})
        data["events"] = [
            {"at": {"relative": {"after": "missing"}}, "person": "alex", "action": "retire"},
            {"at": 2027, "person": "ghost", "action": "retire"},
            {"at": 2027, "person": "alex", "action": "sell_home", "home": "nowhere"},
            {"at": 2027, "person": "alex", "action": "contribute", "account": "missing", "amount": 1},
        ]
        found = codes(validate_spec(data), ERROR)
        self.assertEqual(found.count("duplicate_id"), 1)
        self.assertEqual(found.count("unknown_reference"), 6)

    def test_event_targets_must_have_the_right_kind(self):
        data = minimal()
        data["people"][0]["housing"] = [{"kind": "rental", "id": "apt", "rent_monthly": 900, "rent_growth_pct": 3}]
        data["events"] = [{"at": 2027, "person": "alex", "action": "sell_home", "home": "apt"}]
        self.assertEqual(codes(validate_spec(data)), ["unknown_reference"])

    def test_event_added_accounts_are_checked(self):
        data = minimal()
        data["events"] = [
            {"at": 2027, "person": "alex", "action": "add_account", "account": {"kind": "401k"}},
            {"at": 2027, "person": "alex", "action": "add_account", "account": {"kind": "401k", "job": "nope"}},
            {"at": 2027, "person": "alex", "action": "add_account", "account": {"kind": "529", "beneficiary": "kid"}},
        ]
        # A standalone 401k (the first event) is supported.
        self.assertEqual(sorted(codes(validate_spec(data))), ["unknown_reference", "unknown_reference"])

    def test_claim_age_relative_to_another_person(self):
        data = _couple()
        data["people"][0].update(age=60, birth="1966-01")
        data["people"][1].update(age=65, birth="1961-01")
        data["people"][0]["public_pensions"] = [{"program": "social_security", "claim_age": 67}]
        data["meta"]["end_year"] = 2040
        data["events"] = [
            {"at": {"age": 65, "person": "bo"}, "person": "alex", "action": "claim_social_security"},
        ]
        self.assertIn("ss_claim_too_early", codes(validate_spec(data)))

    def test_relative_cycle(self):
        data = minimal()
        data["events"] = [
            {"id": "a", "at": {"relative": {"after": "b"}}, "person": "alex", "action": "retire"},
            {"id": "b", "at": {"relative": {"after": "a"}}, "person": "alex", "action": "retire"},
        ]
        self.assertIn("event_cycle", codes(validate_spec(data)))


class TestSpecWarnings(unittest.TestCase):
    def test_ltc_policy_without_the_care_model(self):
        """An ltc policy whose holder has no long_term_care model only pays premiums: warn."""
        data = minimal()
        data["people"][0]["insurance"] = [{"kind": "ltc", "premium_annual": 3000, "coverage_amount": 100000}]
        (finding,) = [f for f in validate_spec(data) if f.code == "ltc_policy_without_care"]
        self.assertEqual(finding.level, WARNING)
        self.assertEqual(finding.path, "people[0].healthcare.long_term_care")
        data["people"][0]["healthcare"] = {"long_term_care": True}
        self.assertNotIn("ltc_policy_without_care", codes(validate_spec(data)))

    def test_mortality_without_healthcare_has_no_end_of_life_costs(self):
        """A person who can die but has no healthcare block pays no funeral or final medical costs: an
        assumption warning."""
        data = minimal(mortality="stochastic")
        self.assertNotIn("no_end_of_life_costs", codes(validate_spec(data)))
        (finding,) = [f for f in validate_spec(data, include_assumptions=True) if f.code == "no_end_of_life_costs"]
        self.assertEqual(finding.path, "people[0].healthcare")
        data["people"][0]["healthcare"] = {"medicare": True}
        self.assertNotIn("no_end_of_life_costs", codes(validate_spec(data, include_assumptions=True)))
        # A fixed death age after the run ends does not warn.
        data = minimal(mortality="fixed_age", death_age=90)
        self.assertNotIn("no_end_of_life_costs", codes(validate_spec(data, include_assumptions=True)))

    def test_medicaid_needs_long_term_care(self):
        data = minimal()
        data["people"][0]["healthcare"] = {"medicaid": True}
        self.assertTrue(any(f.level == ERROR for f in validate_spec(data)))

    def test_facility_spending_offset_needs_long_term_care_and_a_percentage(self):
        for healthcare in (
            {"facility_spending_offset_pct": 50},
            {"long_term_care": True, "facility_spending_offset_pct": 150},
        ):
            with self.subTest(healthcare=healthcare):
                data = minimal()
                data["people"][0]["healthcare"] = healthcare
                self.assertTrue(any(f.level == ERROR for f in validate_spec(data)))
        data = minimal()
        data["people"][0]["healthcare"] = {"long_term_care": True, "facility_spending_offset_pct": 50}
        self.assertFalse(any(f.level == ERROR for f in validate_spec(data)))

    def test_fraction_looking_percent_names_the_field_and_value(self):
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "brokerage", "balance": 1000, "growth_pct": 0.045})
        (finding,) = [f for f in validate_spec(data) if f.code == "fraction_percent"]
        self.assertEqual(finding.level, WARNING)
        self.assertEqual(finding.code, "fraction_percent")
        self.assertEqual(finding.path, "people[0].accounts[1].growth_pct")
        self.assertIn("did you mean 4.5", finding.fix)
        # A legitimately small rate on a field that is normally below 1 does not warn.
        data = minimal()
        data["people"][0]["accounts"][0]["interest_pct"] = 0.5
        self.assertEqual(validate_spec(data), [])

    def test_two_adults_not_married(self):
        data = _couple()
        data["relationships"] = {}
        self.assertEqual(codes(validate_spec(data)), ["unmarried_adults"])
        data["relationships"] = {"marriages": [{"spouses": ["alex", "bo"], "year": 2029}]}
        self.assertEqual(codes(validate_spec(data)), ["unmarried_adults"])  # single until 2029
        self.assertEqual(validate_spec(_couple()), [])

    def test_all_accounts_on_fixed_growth(self):
        data = minimal()
        data["people"][0]["accounts"] += [
            {"kind": "brokerage", "balance": 1, "growth_pct": 6},
            {"kind": "roth_ira", "balance": 1, "growth_pct": 6},
        ]
        self.assertEqual(codes(validate_spec(data)), ["fixed_growth"])
        data["people"][0]["accounts"][2]["growth_pct"] = "economy"
        self.assertEqual(validate_spec(data), [])

    def test_mortgage_inconsistencies(self):
        def home(mortgage):
            data = minimal()
            data["people"][0]["housing"] = [
                {
                    "kind": "home",
                    "purchase_price": 400000,
                    "mortgage": mortgage,
                    "expenses": {"property_tax_pct": 1, "insurance_pct": 0.5},
                }
            ]
            return codes(validate_spec(data))

        base = {"original_amount": 300000, "rate_pct": 6, "term_years": 30}
        self.assertEqual(home(base), [])
        self.assertEqual(home({**base, "origination": "2018-06"}), [])
        self.assertEqual(home({**base, "origination": "2018-06", "balance": 265000}), [])
        self.assertEqual(home({**base, "origination": "2018-06", "balance": 120000}), [])  # prepaid
        self.assertEqual(home({**base, "origination": "2018-06", "balance": 290000}), ["loan_terms"])
        self.assertEqual(home({**base, "payment_monthly": 2600}), ["mortgage_inconsistent"])  # escrow included

    def test_rent_left_at_core_default(self):
        data = minimal()
        data["people"][0]["housing"] = [{"kind": "rental", "rent_monthly": 1500}]
        self.assertEqual(codes(validate_spec(data)), ["default_rent_growth"])
        data["people"][0]["housing"][0]["rent_growth_pct"] = 5
        self.assertEqual(validate_spec(data), [])

    def test_zero_growth_spending_and_salary(self):
        data = minimal()
        data["people"][0]["spending"] = {"amount_annual": 30000}
        data["people"][0]["jobs"][0]["raise_pct"] = 0
        findings = validate_spec(data)
        self.assertEqual(codes(findings), ["zero_growth", "zero_growth"])

    def test_bonds_as_bank_account_and_primary(self):
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "bank", "company": "Treasury Direct", "type": "Bonds"})
        self.assertEqual(sorted(codes(validate_spec(data))), ["bonds_as_bank", "no_primary_bank"])
        data["people"][0]["accounts"][0]["primary"] = True
        data["people"][0]["accounts"][1]["primary"] = True
        self.assertIn("invalid", codes(validate_spec(data), ERROR))


def _python_household():
    """A household written in Python the way the original notebook did (synthetic data).

    It reproduces the notebook's problems: a marriage LifeEvent dated before the start year (so it
    never fires), core's 0% spending/salary growth defaults, and a bank account standing in for bonds.
    ``LifeEvents`` itself refuses a past-dated event, so the schedule here is mutated
    directly (as code that bypasses the constructor could) to show the validator still catches it.
    """
    model = LifeModel(start_year=2026, end_year=2030)
    family = Family(model)
    kim = Person(family, "Kim", age=41, retirement_age=60, spending=Spending(model, base_annual=24000))
    ray = Person(family, "Ray", age=43, retirement_age=62, spending=Spending(model, base_annual=20000))
    BankAccount(kim, company="Big Bank", balance=10000)
    BankAccount(kim, company="Treasury Direct", type="Bonds", balance=50000, interest_pct=4.0)
    BankAccount(ray, company="Big Bank", balance=8000)
    Job(kim, company="Example Co", role="Engineer", salary=Salary(model, base_annual=120000))
    Job(ray, company="Example Org", role="Teacher", salary=Salary(model, base_annual=60000, raise_pct=2))
    LifeEvents(model).life_events.append(LifeEvent(2024, "Kim and Ray get married", kim.get_married, ray))
    return model


class TestModelValidation(unittest.TestCase):
    def test_core_refuses_past_dated_life_events(self):
        model = LifeModel(start_year=2026, end_year=2030)
        family = Family(model)
        kim = Person(family, "Kim", age=41, retirement_age=60, spending=Spending(model, base_annual=1))
        ray = Person(family, "Ray", age=43, retirement_age=62, spending=Spending(model, base_annual=1))
        with self.assertRaises(ValueError):
            LifeEvents(model, [LifeEvent(2024, "Kim and Ray get married", kim.get_married, ray)])

    def test_python_household_reports_the_notebook_problems(self):
        findings = _python_household().validate()
        by_code = {f.code: f for f in findings}
        self.assertEqual(by_code["event_before_start"].level, ERROR)
        self.assertIn("2024", by_code["event_before_start"].message)
        self.assertEqual(by_code["bonds_as_bank"].level, WARNING)
        self.assertEqual(by_code["unmarried_adults"].level, WARNING)
        zero = [f for f in findings if f.code == "zero_growth"]
        self.assertEqual(len(zero), 3)  # two spending, one salary

    def test_model_errors(self):
        from ..countries.us.config import UnknownStateError

        model = LifeModel(start_year=2026)
        family = Family(model)
        # A state without a tax pack is refused when the person is built (no silent flat rate).
        with self.assertRaises(UnknownStateError):
            Person(family, "Solo", age=70, retirement_age=65, spending=Spending(model, base_annual=1), state="ZZ")
        person = Person(family, "Solo", age=70, retirement_age=65, spending=Spending(model, base_annual=1), state="CA")
        # a timeline edited past the constructor's check
        person._residency = [(person._residency[0][0], Jurisdiction("US", "ZZ"))]
        Job(person, company="Co", role="Dev", salary=Salary(model, base_annual=1, raise_pct=0.03))
        Apartment(person, "Flat", 1000)
        found = codes(model.validate())
        for code in ("unknown_state", "no_bank_account", "retirement_before_age", "default_rent_growth"):
            self.assertIn(code, found)
        self.assertIn("fraction_percent", found)

    def test_deprecated_match_on_a_model(self):
        import warnings

        from ..countries.us.agents.job401k import Job401kAccount

        model = LifeModel(start_year=2026)
        person = Person(
            Family(model), "M", age=30, retirement_age=65, spending=Spending(model, base_annual=1, growth_pct=2)
        )
        BankAccount(person, company="Bank", balance=5)
        job = Job(person, company="Co", role="Dev", salary=Salary(model, base_annual=1, raise_pct=2))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            Job401kAccount(job=job, company_match_percent=6)
        self.assertIn("deprecated_match", codes(model.validate(), WARNING))

    def test_negative_balance(self):
        model = LifeModel(start_year=2026)
        person = Person(Family(model), "Neg", age=30, retirement_age=65, spending=Spending(model, base_annual=1))
        BankAccount(person, company="Bank", balance=-5)
        self.assertIn("negative_balance", codes(model.validate(), ERROR))

    def test_built_examples_validate_like_their_specs(self):
        for name in ("married_homeowners", "single_renter", "retiree_couple"):
            with self.subTest(example=name):
                model = build_model(load_example(name))
                self.assertEqual(codes(model.validate(), ERROR), [])

    def test_spec_rendering_of_the_python_household(self):
        """The same household as a spec reports the same problems before anything is built."""
        from ..spec import spec_from_model

        model = _python_household()
        spec = spec_from_model(model)
        data = spec.model_dump(mode="json", exclude_defaults=True)
        data["events"] = [{"at": 2024, "person": "kim", "spouse": "ray", "action": "marry"}]
        found = codes(validate_spec(data))
        for code in ("event_before_start", "bonds_as_bank", "zero_growth", "unmarried_adults"):
            self.assertIn(code, found)


if __name__ == "__main__":
    unittest.main()
