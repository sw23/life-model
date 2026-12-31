# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian pack's structure: registration, the spec fragment, the config, the features and the refusal to run
a household whose features are not filled in.

**The wiring worksheet** (:class:`TestATestOnlyFillRunsAHousehold`). With the federal and Ontario parts filled in
by stubs that tax all income at 10% and 5% (``tests/ca_fill.py``; obviously not Canadian law), a retired Ontario
resident with a 24,000 CAD pension, a 50,000 CAD bank account paying no interest and 12,000 CAD of spending in 2026:

* income 12 x 2,000 = 24,000 CAD; federal 2,400, Ontario 1,200, total 3,600 (no withholding or instalments, so all
  of it is due);
* nobody pays as they go, so the year settles as a December lump from the bank;
* bank at the end of 2026: 50,000 + 24,000 - 12,000 - 3,600 = 58,400 CAD.

Every run is under strict checks.
"""

import ast
import fnmatch
import re
import unittest
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

from ..account.registered import RegisteredAccount
from ..api import build
from ..countries import (
    RegionFieldError,
    UnknownRegionError,
    get_country,
    known_countries,
    parse_jurisdiction,
    require_supported,
)
from ..countries.ca import features
from ..countries.ca.calendar import CA_TAX_CALENDAR, benefit_year_months
from ..countries.ca.config import CAConfigModel, CATaxYear
from ..countries.ca.features import CountryFeatureMissing
from ..countries.ca.hooks import CA_HEALTH_SYSTEM, CA_MORTALITY_TABLE, CA_PROPERTY_RULES
from ..countries.ca.pensions import CA_CPP, CA_OAS
from ..countries.ca.profile import CAProfile
from ..countries.ca.provinces import PROVINCE_CODES
from ..countries.ca.tax_system import CA_TAX_SYSTEM
from ..insurance.public_pension import PublicPensionClaim
from ..model import LifeModel
from ..people.family import Family
from ..people.person import GenderAtBirth, Person, Spending
from ..spec import loads
from ..spec.validate import validate_spec
from ..tax_system import RESIDENT, Segment
from .ca_fill import MINIMAL_FEATURES, MINIMAL_SPEC, fill, stub_federal_tax
from .spec_helpers import minimal

PACK = Path(__file__).resolve().parents[1] / "countries" / "ca"
REPO = Path(__file__).resolve().parents[3]


def ca_person(**overrides) -> dict:
    """A minimal Ontario resident (no job), as raw spec data."""
    person = {
        "id": "rae",
        "name": "Rae",
        "age": 40,
        "birth": "1986-01",
        "retirement_age": 65,
        "residency": [{"country": "CA", "province": "ON"}],
        "spending": {"amount_annual": 12000, "growth_pct": 2},
        "accounts": [{"kind": "bank", "id": "bank", "company": "Lakeshore Bank", "balance": 20000}],
    }
    person.update(overrides)
    return person


def ca_spec(**overrides) -> dict:
    return {
        "meta": {"name": "ca", "start_year": 2026, "end_year": 2027, "default_country": "CA"},
        "people": [ca_person(**overrides)],
    }


def codes(findings) -> list[str]:
    return [f.code for f in findings]


def incomplete(findings) -> dict[str, str]:
    """``{feature code: message}`` of the ``country_data_incomplete`` errors."""
    found = {}
    for f in findings:
        if f.code == "country_data_incomplete":
            found[re.match(r"Canada's '(\w+)' feature", f.message).group(1)] = f.message
    return found


@contextmanager
def unfilled(code: str):
    """The features with ``code`` not filled in."""
    replaced = tuple(replace(f, status=features.MISSING) if f.code == code else f for f in features.FEATURES)
    with mock.patch.object(features, "FEATURES", replaced):
        yield


class TestRegistration(unittest.TestCase):
    def test_canada_is_registered_after_the_united_states(self):
        canada = get_country("CA")
        self.assertEqual([c.code for c in known_countries()][:2], ["US", "CA"])
        self.assertEqual((canada.name, canada.currency.code, canada.region_field), ("Canada", "CAD", "province"))
        self.assertIs(canada.tax_system, CA_TAX_SYSTEM)
        self.assertIs(canada.config_model, CAConfigModel)
        self.assertEqual(canada.public_pensions, (CA_CPP, CA_OAS))
        self.assertIs(canada.profile_factory, CAProfile)
        self.assertIs(require_supported("CA"), canada)

    def test_the_thirteen_provinces_and_territories(self):
        self.assertEqual(
            sorted(PROVINCE_CODES),
            ["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"],
        )
        self.assertEqual(parse_jurisdiction("CA", province="ON").region, "ON")
        with self.assertRaisesRegex(RegionFieldError, "uses 'province', not 'state'"):
            parse_jurisdiction("CA", state="ON")

    def test_a_person_can_live_only_in_a_province_with_a_tax_pack(self):
        model = LifeModel(start_year=2026, end_year=2026)
        check = get_country("CA").check_region
        check(model, "ON")
        for code in sorted(PROVINCE_CODES - {"ON"}):
            with self.subTest(code), self.assertRaisesRegex(UnknownRegionError, "no tax pack"):
                check(model, code)

    def test_the_structural_rules(self):
        self.assertEqual((CA_TAX_CALENDAR.settlement_month, CA_TAX_CALENDAR.settlement_day), (4, 30))
        self.assertEqual(CA_TAX_CALENDAR.tax_year_end_month, 12)
        self.assertEqual(CA_TAX_CALENDAR.instalment_dates, ((0, 3, 15), (0, 6, 15), (0, 9, 15), (0, 12, 15)))
        months = benefit_year_months(2026)
        self.assertEqual((months[0], months[-1], len(months)), ((2027, 7), (2028, 6), 12))
        self.assertEqual(CA_TAX_SYSTEM.currency, "CAD")


class TestTheSpecFragment(unittest.TestCase):
    def test_a_canadian_residence_validates(self):
        found = codes(validate_spec(ca_spec()))
        for code in ("unknown_country", "unsupported_country", "wrong_region_field", "unknown_region"):
            self.assertNotIn(code, found)
        entry = ca_spec(residency=[{"from": "2026-01", "country": "CA", "province": "ON"}])
        self.assertNotIn("wrong_region_field", codes(validate_spec(entry)))

    def test_state_with_country_ca_names_province(self):
        findings = validate_spec(ca_spec(residency=[{"country": "CA", "state": "ON"}]))
        (wrong,) = [f for f in findings if f.code == "wrong_region_field"]
        self.assertIn("'province'", wrong.message)
        self.assertIn("province", wrong.fix)

    def test_a_province_without_a_pack_and_a_missing_province_are_errors(self):
        (no_pack,) = [
            f
            for f in validate_spec(ca_spec(residency=[{"country": "CA", "province": "BC"}]))
            if f.code == "unknown_region"
        ]
        self.assertIn("British Columbia (BC)", no_pack.message)
        self.assertIn("Ontario (ON)", no_pack.message)
        self.assertIn("missing_region", codes(validate_spec(ca_spec(residency=[{"country": "CA"}]))))

    def test_the_pensions_election_kinds_and_events_are_registered(self):
        spec = loads(
            yaml.safe_dump(
                {
                    **ca_spec(
                        accounts=[{"kind": "tfsa", "country": "CA", "opening_room": 7000}],
                        public_pensions=[
                            {"program": "ca_cpp", "statement_at_65_monthly": 900},
                        ],
                        prior_residence=[{"country": "CA", "years": 20}],
                    ),
                    "tax_elections": [{"election": "pension_split", "person": "rae", "share_pct": 30, "from": 2028}],
                    "events": [
                        {"action": "convert_rrsp_to_rrif", "person": "rae", "at": {"year": 2027}},
                        {
                            "action": "hbp_withdrawal",
                            "person": "rae",
                            "at": {"year": 2027},
                            "account": "rrsp",
                            "amount": 1,
                            "home": "condo",
                        },
                    ],
                }
            )
        )
        self.assertEqual(spec.people[0].public_pension("ca_cpp").statement_at_65_monthly, 900)
        self.assertEqual(
            (spec.people[0].prior_residence[0].country, spec.people[0].prior_residence[0].years), ("CA", 20)
        )
        self.assertEqual((spec.tax_elections[0].value, spec.tax_elections[0].from_), (30, 2028))
        self.assertEqual([e.action for e in spec.events], ["convert_rrsp_to_rrif", "hbp_withdrawal"])
        for kind in ("rrsp", "spousal_rrsp", "rrif", "tfsa", "fhsa", "lira", "rpp_dc"):
            data = ca_spec(accounts=[{"kind": kind, "country": "CA"}])
            self.assertEqual(loads(yaml.safe_dump(data)).people[0].accounts[0].kind, kind)

    def test_a_us_spec_is_unchanged(self):
        data = minimal()
        self.assertNotIn("canada", loads(yaml.safe_dump(data)).people[0].model_dump(mode="json"))
        found = codes(validate_spec(data))
        for code in ("country_data_incomplete", "country_data_partial", "missing_region"):
            self.assertNotIn(code, found)


class TestCountryDataIncomplete(unittest.TestCase):
    def test_a_tfsa_account_names_the_tfsa_feature(self):
        with unfilled("tfsa"):
            findings = validate_spec(ca_spec(accounts=[{"kind": "tfsa", "country": "CA", "balance": 1000}]))
        missing = incomplete(findings)
        self.assertIn("tfsa", missing)
        self.assertIn("Tax-Free Savings Account", missing["tfsa"])
        self.assertIn("the tfsa account (people[0].accounts[0])", missing["tfsa"])
        (tfsa,) = [f for f in findings if f.code == "country_data_incomplete" and "'tfsa'" in f.message]
        self.assertEqual(tfsa.path, "people[0].accounts[0]")
        self.assertIn("CONTRIBUTING.md", tfsa.fix)

    def test_every_resident_needs_the_federal_and_provincial_parts(self):
        for code in ("federal_tax", "ontario_tax"):
            with self.subTest(code), unfilled(code):
                self.assertEqual(set(incomplete(validate_spec(ca_spec()))), {code})
        self.assertEqual(incomplete(validate_spec(ca_spec())), {})  # both are filled in
        for code in ("gst_credit", "trillium"):
            with self.subTest(code), unfilled(code):
                self.assertEqual(set(incomplete(validate_spec(ca_spec()))), {code})

    def test_a_run_before_the_first_published_year_is_an_error(self):
        spec = ca_spec()
        spec["meta"]["start_year"] = 2025
        (early,) = [f for f in validate_spec(spec) if f.code == "country_year_not_published"]
        self.assertEqual(early.path, "meta.start_year")
        self.assertIn("2026", early.message)
        self.assertNotIn("country_year_not_published", codes(validate_spec(ca_spec())))

    def test_what_each_input_needs(self):
        cases = {
            "payroll": {"jobs": [{"id": "job", "company": "Co", "salary_annual": 80000}]},
            "rrsp ": {
                "jobs": [{"id": "job", "company": "Co", "salary_annual": 80000, "canada": {"pension_adjustment": 5000}}]
            },
            "payroll ": {
                "accounts": [
                    {"kind": "pension", "company": "Co", "vesting_years": 0, "benefit_annual": 12000, "start_age": 65}
                ]
            },
            "rrsp": {"accounts": [{"kind": "rrsp", "country": "CA"}]},
            "rrif": {"accounts": [{"kind": "rrif", "country": "CA"}]},
            "tfsa": {"accounts": [{"kind": "tfsa", "country": "CA"}]},
            "group_plans": {"accounts": [{"kind": "rpp_dc", "country": "CA"}]},
            "group_plans ": {"accounts": [{"kind": "lira", "country": "CA"}]},
            "fhsa": {"accounts": [{"kind": "fhsa", "country": "CA"}]},
            "non_registered_acb": {"accounts": [{"kind": "brokerage", "company": "Broker", "balance": 1000}]},
            "cpp": {"public_pensions": [{"program": "ca_cpp", "statement_at_65_monthly": 900}]},
            "ccb": {"children": [{"id": "kid", "name": "Kid", "birth_year": 2020}]},
            "life_table": {"mortality": "stochastic"},
            "death": {"mortality": "fixed_age", "death_age": 41},
            "health": {"healthcare": {"medical_costs": True}},
            "cross_border": {"public_pensions": [{"program": "social_security", "claim_age": 67}]},
        }
        for feature, overrides in cases.items():
            with self.subTest(feature=feature), unfilled(feature.strip()):
                self.assertIn(feature.strip(), incomplete(validate_spec(ca_spec(**overrides))))

    def test_an_annuity_or_a_priced_pension_needs_the_life_table(self):
        """An annuity, a pension's computed lump sum and its actuarial survivor reduction are priced on the life table
        of the country the annuitant lives in."""
        from ..countries.ca.validate import _account_features
        from ..spec import schema as s

        pension = {"kind": "pension", "company": "Co", "vesting_years": 0, "benefit_annual": 12000, "start_age": 65}
        priced = (
            {"kind": "annuity", "annuity_type": "immediate", "balance": 100000},
            {**pension, "lump_sum_option": True},
        )
        for account in priced:
            with self.subTest(account=account):
                missing = incomplete(validate_spec(ca_spec(accounts=[account])))
                self.assertIn("life_table", missing)
                self.assertIn("priced on the life table (people[0].accounts[0])", missing["life_table"])
        for account in (pension, {**pension, "lump_sum_option": True, "lump_sum_amount": 150000}):
            with self.subTest(account=account):
                self.assertNotIn("life_table", incomplete(validate_spec(ca_spec(accounts=[account]))))
        actuarial = s.Pension.model_construct(
            **{**s.Pension(**pension).model_dump(), "survivor_pct": 50, "survivor_reduction_pct": "actuarial"}
        )
        self.assertIn("life_table", dict(_account_features(actuarial)))

    def test_canadian_fields_of_a_non_residents_job_need_cross_border(self):
        data = minimal()
        data["people"][0]["jobs"] = [
            {"id": "job", "company": "Co", "salary_annual": 80000, "canada": {"pension_adjustment": 5000}}
        ]
        self.assertEqual(set(incomplete(validate_spec(data))), {"cross_border"})

    def test_canadian_fields_of_a_non_residents_home_purchase_need_cross_border(self):
        home = {"kind": "home", "id": "flat", "purchase_price": 500000, "expenses": {}}
        event = {"action": "buy_home", "person": "alex", "at": {"year": 2026}, "home": home, "down_payment": 500000}
        for block in ({"first_time_buyer": True}, {"municipality": "Toronto"}):
            with self.subTest(block=block):
                data = minimal()
                data["events"] = [{**event, "canada": block}]
                self.assertEqual(set(incomplete(validate_spec(data))), {"cross_border"})

    def test_a_purchases_block_reaches_the_purchase(self):
        """A ``buy_home`` event's ``canada`` is delivered to the home's purchase, where the housing feature reads it."""
        from ..countries import item_block

        fill(self, *MINIMAL_FEATURES, "housing")
        home = {
            "kind": "home",
            "id": "flat",
            "name": "Flat",
            "purchase_price": 500000,
            "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
        }
        event = {"action": "buy_home", "person": "rae", "at": {"year": 2026}, "home": home, "down_payment": 500000}
        spec = loads(_minimal(events=[{**event, "canada": {"municipality": "Toronto"}}]))
        self.assertNotIn("country_data_incomplete", codes(validate_spec(spec)))
        from ..spec.builder import build_model

        model = build_model(spec, seed=1, check=False)
        model.step()
        flat = model.household.items["flat"]
        self.assertEqual(item_block(flat.purchase, "CA").municipality, "Toronto")

    def test_a_non_resident_with_a_canadian_account_needs_cross_border(self):
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "bank", "company": "Lakeshore Bank", "country": "CA"})
        self.assertEqual(set(incomplete(validate_spec(data))), {"cross_border"})

    def test_a_us_person_in_canada_is_warned_of_the_missing_credit(self):
        fill(self, *MINIMAL_FEATURES)
        green_card = {"country": "US", "kind": "permanent_resident"}
        for citizenship, path in (
            (["CA", "US"], "people[0].citizenship[1]"),
            ([green_card], "people[0].citizenship[0]"),
        ):
            with self.subTest(citizenship=citizenship):
                spec = loads(_minimal(person={"citizenship": citizenship}))
                found = [f for f in validate_spec(spec) if f.code == "us_tax_without_credit"]
                self.assertEqual([(f.level, f.path) for f in found], [("warning", path)])
        spec = loads(_minimal(person={"citizenship": ["CA"]}))
        self.assertNotIn("us_tax_without_credit", [f.code for f in validate_spec(spec)])

    def test_a_non_resident_canadian_citizen_needs_cross_border(self):
        """Canada connects to its citizens abroad (non-resident months), so its treatment of their accounts is asked:
        the validator refuses what the run would raise on."""
        for entry in ("CA", {"country": "CA"}):
            with self.subTest(entry=entry):
                data = minimal()
                data["people"][0]["citizenship"] = ["US", entry]
                findings = validate_spec(data)
                self.assertEqual(set(incomplete(findings)), {"cross_border"})
                self.assertIn("people[0].citizenship[1]", [f.path for f in findings])

    def test_a_non_residents_claim_on_a_canadian_pension_needs_the_pension_and_cross_border(self):
        data = minimal()
        data["events"] = [
            {
                "action": "claim_public_pension",
                "person": data["people"][0]["id"],
                "at": {"age": 66},
                "program": "ca_cpp",
            }
        ]
        self.assertEqual(set(incomplete(validate_spec(data))), {"cross_border"})
        with unfilled("cpp"):
            self.assertEqual(set(incomplete(validate_spec(data))), {"cpp", "cross_border"})
        data["events"][0]["program"] = "ca_oas"
        self.assertEqual(set(incomplete(validate_spec(data))), {"cross_border"})
        with unfilled("oas"):
            self.assertEqual(set(incomplete(validate_spec(data))), {"oas", "cross_border"})

    def test_a_residents_oas_claim_needs_oas_and_earlier_years_in_canada_alone_do_not(self):
        data = ca_spec(prior_residence=[{"country": "CA", "years": 20}])
        claim = {"action": "claim_public_pension", "person": "rae", "at": {"age": 66}, "program": "ca_oas"}
        self.assertNotIn("oas", incomplete(validate_spec({**data, "events": [claim]})))
        with unfilled("oas"):
            self.assertNotIn("oas", incomplete(validate_spec(data)))
            self.assertIn("oas", incomplete(validate_spec({**data, "events": [claim]})))

    def test_a_filled_feature_is_let_through_and_a_partial_one_warns(self):
        spec = ca_spec(accounts=[{"kind": "tfsa", "country": "CA"}])
        self.assertNotIn("tfsa", incomplete(validate_spec(spec)))
        partial = tuple(
            replace(f, status=features.PARTIAL, note="No successor holder yet.") if f.code == "tfsa" else f
            for f in features.FEATURES
        )
        with mock.patch.object(features, "FEATURES", partial):
            (warning,) = [f for f in validate_spec(spec) if f.code == "country_data_partial"]
        self.assertIn("No successor holder yet.", warning.message)

    def test_the_year_table_needs_indexation_past_its_last_year(self):
        from ..countries.ca import validate as ca_validate

        only_2026 = mock.patch.object(
            ca_validate, "_packaged_config", lambda: CAConfigModel(tax_years={2026: CATaxYear()})
        )
        with only_2026, unfilled("indexation"):
            self.assertIn("indexation", incomplete(validate_spec(ca_spec())))
            spec = ca_spec()
            spec["meta"]["end_year"] = 2026
            self.assertNotIn("indexation", incomplete(validate_spec(spec)))


class TestTheCodeRaisesUntilFilled(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2027)

    def _person(self, **where) -> Person:
        from ..jurisdiction import Jurisdiction

        where = where or {"jurisdiction": Jurisdiction("CA", "ON")}
        return Person(Family(self.model), "Rae", age=40, retirement_age=65, spending=Spending(self.model, 0), **where)

    def test_an_unfilled_household_raises_naming_the_feature(self):
        """The validator refuses it first; built without the checks, the run raises at the first part it needs: the
        month's medical costs, which are the health feature's."""
        from ..spec.builder import build_model

        spec = _minimal(person={"healthcare": {"medical_costs": True}})
        model = build_model(loads(spec), seed=1, check=False)
        with self.assertRaisesRegex(CountryFeatureMissing, "'health' feature"):
            model.run()
        self.assertEqual((model.year, model.month), (2026, 1))

    def test_parts_raise(self):
        person = self._person()
        for call, feature in (
            (lambda: RegisteredAccount(person, "lira", country="CA"), "group_plans"),
            (lambda: RegisteredAccount(person, "rpp_dc", country="CA"), "group_plans"),
            (lambda: CA_HEALTH_SYSTEM.coverage(person, 2026, 1), "health"),
            (lambda: CA_HEALTH_SYSTEM.long_term_care_program(person).eligible(None), "health"),
            (lambda: CA_HEALTH_SYSTEM.long_term_care_program(person).patient_pay(None, 1.0), "health"),
            (lambda: CA_HEALTH_SYSTEM.long_term_care_program(person).after_month(None), "health"),
            (lambda: CA_MORTALITY_TABLE.annual_probability(40, GenderAtBirth.FEMALE), "life_table"),
            (lambda: CA_TAX_SYSTEM.on_emigrate(person, (2026, 1)), "cross_border"),
        ):
            with self.subTest(feature=feature):
                with self.assertRaises(CountryFeatureMissing) as caught:
                    call()
                self.assertEqual(caught.exception.feature, feature)

    def test_a_benefit_is_paid_to_a_resident_at_the_start_of_the_month(self):
        """A Canadian benefit is paid to a recipient living in Canada that month, nobody abroad; in the month a recipient
        dies, to the surviving spouse, or nobody."""
        from ..tax_system import ScheduledPayment

        person, american = self._person(), self._person(state="TX")
        payment = ScheduledPayment("ccb", (2026, 7), 100.0, person.unique_id)
        self.assertIs(CA_TAX_SYSTEM.benefit_recipient(payment, person, (2026, 7)), person)
        self.assertIsNone(CA_TAX_SYSTEM.benefit_recipient(payment, american, (2026, 7)))
        person.is_deceased = True
        self.assertIsNone(CA_TAX_SYSTEM.benefit_recipient(payment, person, (2026, 7)))
        person.spouse = self._person()
        self.assertIs(CA_TAX_SYSTEM.benefit_recipient(payment, person, (2026, 7)), person.spouse)

    def test_what_canada_withholds_at_payment(self):
        """Canada is asked about a pension's payment and Old Age Security, not the Canada Pension Plan; what it
        withholds from a payment to a non-resident is the cross_border feature's."""
        from types import SimpleNamespace

        self.assertTrue(CA_TAX_SYSTEM.withholds_at_payment(None, None, "pension"))
        self.assertTrue(CA_TAX_SYSTEM.withholds_at_payment(SimpleNamespace(program="ca_oas"), None, "public_pension"))
        self.assertFalse(CA_TAX_SYSTEM.withholds_at_payment(SimpleNamespace(program="ca_cpp"), None, "public_pension"))
        with self.assertRaises(CountryFeatureMissing) as caught:
            CA_TAX_SYSTEM.payment_withholding(None, self._person(state="TX"), 100.0, "pension")
        self.assertEqual(caught.exception.feature, "cross_border")

    def test_withholding_is_recorded_for_the_payee_of_any_payer(self):
        """A payer without an ``owner`` (a public pension claim, a pension) records toward its ``person``'s return."""
        from types import SimpleNamespace

        from ..tax_system import PayrollItem

        person = self._person()
        claim = SimpleNamespace(person=person, model=self.model, currency="CAD")
        CA_TAX_SYSTEM.record_withholding(claim, (PayrollItem("income_tax", 120.0),))
        self.assertEqual(person.profile("CA").payments[2026].withheld, 120.0)

    def test_connections_and_filing(self):
        person = self._person()
        self.assertEqual(CA_TAX_SYSTEM.connections(person, 2026), [Segment(RESIDENT, 1, 12)])
        (unit,) = CA_TAX_SYSTEM.filing_units([person], 2026, None)
        self.assertEqual((unit.kind, unit.members), ("individual", (person,)))
        self.assertIsInstance(person.profile("CA"), CAProfile)
        american = self._person(state="TX")
        self.assertEqual(CA_TAX_SYSTEM.connections(american, 2026), [])


class TestATestOnlyFillRunsAHousehold(unittest.TestCase):
    """See the module docstring's worksheet."""

    def test_filling_only_the_federal_part_leaves_ontario_named(self):
        fill(self, "federal_tax", "payroll")
        with unfilled("ontario_tax"):
            self.assertEqual(set(incomplete(validate_spec(loads(MINIMAL_SPEC)))), {"ontario_tax"})

    def test_the_minimal_household_runs(self):
        fill(self, *MINIMAL_FEATURES)
        model = build(MINIMAL_SPEC, seed=1, checks="strict")
        result = model.run()
        uid = next(key[2] for key in result.tax_returns.system_keys() if key[0] == "CA")
        tax = result.tax_returns.result(("CA", 2026, uid))
        self.assertEqual((tax.currency, tax.income_tax_national, tax.income_tax_regional), ("CAD", 2400.0, 1200.0))
        self.assertEqual((tax.total, tax.balance_due), (3600.0, 3600.0))
        self.assertEqual(tax.detail.lines["T1:26000"], 24000.0)
        bank = next(a for a in model.agents if getattr(a, "company", None) == "Lakeshore Bank")
        self.assertAlmostEqual(bank.balance, 58400.0, places=6)
        text = result.explain(2026)
        self.assertIn("(Canada, CA)", text)
        self.assertIn("T1:42000", text)


class TestPublicPensionIncome(unittest.TestCase):
    def test_the_return_reads_a_benefit_at_its_gross(self):
        """A public pension entry carries the benefit as its ``gross`` (``amount`` is the U.S. return's): the
        Canadian return's income has the benefit received."""
        from ..tax.income import IncomeType
        from ..tax_system import TaxInputs

        fill(self, *MINIMAL_FEATURES)
        model = build(MINIMAL_SPEC, seed=1, checks="strict")
        model.step()
        rae = model.household.people["rae"]
        rae.income.add_social_security(500.0, currency="CAD", source_country="CA", source="ca_oas")
        income = CA_TAX_SYSTEM.income(rae, 2026, TaxInputs())
        (item,) = [i for i in income.items if i.income_type == IncomeType.SS_BENEFIT]
        self.assertEqual((item.entry.source, item.amount, item.gross), ("ca_oas", 500.0, 500.0))
        self.assertEqual(income.total(IncomeType.SS_BENEFIT), 500.0)


class TestTheData(unittest.TestCase):
    def test_the_packaged_defaults_name_their_sources(self):
        text = (PACK / "data" / "financial_defaults.yaml").read_text(encoding="utf-8")
        for source in ("CRA", "Finance Canada", "ESDC / Service Canada", "Ontario Ministry of Finance"):
            self.assertIn(source, text)
        self.assertIn("# source:", text)
        config = CAConfigModel.load_defaults()
        years = config.published_years()
        self.assertEqual(years[0], 2026)
        self.assertEqual(list(years), list(range(years[0], years[-1] + 1)))
        self.assertEqual(sorted(config.earlier_years), [years[0] - 2, years[0] - 1])
        # Every section of every year has a "# vintage: <year>, source: <document>" comment above it.
        table = text[text.index("\nearlier_years:\n") : text.index("\nindexation:\n")].replace("\ntax_years:\n", "\n")
        for year in (*sorted(config.earlier_years), *years):
            block = table[table.index(f"\n  {year}:\n") :].split(f"\n  {year + 1}:\n")[0]
            sections = re.findall(r"^    (\w+):$", block, flags=re.MULTILINE)
            self.assertTrue(sections)
            with self.subTest(year=year):
                self.assertEqual(block.count(f"    # vintage: {year}, source: "), len(sections))

    def test_the_sections_have_the_fields_their_features_fill(self):
        """The typed, optional fields a feature fills (none has a default: a value left out of the year table is None)."""
        from ..countries.ca import config

        expected = {
            config.CAFederalYear: ("charitable_high_income_rate_pct", "pension_split_max_pct"),
            config.CAOntarioYear: (
                "age_amount",
                "pension_income_amount",
                "spouse_amount",
                "medical_expense_threshold",
                "charitable_first_tier_rate_pct",
                "charitable_top_rate_pct",
                "lift_maximum",
            ),
            config.CAFHSAYear: ("closing_age",),
            config.CABenefitsYear: ("gst_single_supplement_threshold", "gst_single_supplement_rate_pct"),
            config.CAHousingYear: ("cmhc_long_amortization_surcharge_pct", "cmhc_standard_amortization_years"),
        }
        for model, names in expected.items():
            for name in names:
                with self.subTest(model=model.__name__, field=name):
                    self.assertIsNone(model().__getattribute__(name))

    def test_the_data_files_ship_in_the_package(self):
        import tomllib

        package_data = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]
        shipped = package_data.get("life_model.countries", [])
        data = sorted((PACK / "data").glob("*.yaml"))
        self.assertTrue(data)
        for path in data:
            with self.subTest(path.name):
                name = path.relative_to(PACK.parent).as_posix()
                self.assertTrue(any(fnmatch.fnmatch(name, pattern) for pattern in shipped))

    def test_no_number_in_the_pack_looks_like_law(self):
        """The pack's code holds no amounts or rates: every numeric literal is a structural one (months, the
        benefit year, the settlement and instalment dates, 100 to turn a percent into a fraction, half a cent of rounding) or
        the pack's registry order."""
        allowed = {0, 0.005, 1, 2, 3, 4, 6, 7, 9, 11, 12, 13, 14, 15, 30, 50, 100}
        for path in sorted(PACK.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            order = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.keyword) and node.arg == "order"}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and type(node.value) in (int, float) and id(node) not in order:
                    with self.subTest(file=path.name, line=node.lineno):
                        self.assertIn(node.value, allowed)


class TestTheFeatures(unittest.TestCase):
    def test_every_feature_has_a_status_and_every_raise_names_one(self):
        known = {f.code for f in features.FEATURES}
        self.assertEqual(len(known), len(features.FEATURES))
        for f in features.FEATURES:
            self.assertIn(f.status, features.STATUSES)
            self.assertTrue(f.covers and f.needed_by and f.methods, f.code)
        raised = set()
        for path in sorted(PACK.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "missing" and node.args:
                    argument = node.args[0]
                    if isinstance(argument, ast.Constant):
                        raised.add(argument.value)
        from ..countries.ca.accounts import KIND_FEATURES
        from ..countries.ca.provinces import PROVINCES

        raised |= set(KIND_FEATURES.values()) | {p.tax_feature for p in PROVINCES.values() if p.tax_feature}
        raised |= {CA_CPP.feature, CA_OAS.feature}
        self.assertLessEqual(raised, known)
        # Every missing feature has an extension point in the code that raises until it is filled in.
        self.assertEqual({f.code for f in features.FEATURES if f.status == features.MISSING} - raised, set())

    def test_every_config_key_names_a_config_field(self):
        """Each feature's ``config_keys`` is a path into :class:`CAConfigModel`: ``tax_years.<year>`` then sections and
        a field, the last part optionally a glob over a section's field names (``cpp_*``)."""
        import fnmatch
        import typing

        def model_of(annotation):
            args = [a for a in typing.get_args(annotation) if isinstance(a, type)] or [annotation]
            return next((a for a in args if hasattr(a, "model_fields")), None)

        for f in features.FEATURES:
            for key in f.config_keys:
                with self.subTest(feature=f.code, key=key):
                    parts = key.split(".")
                    if parts[:2] == ["tax_years", "<year>"]:
                        model, parts = CATaxYear, parts[2:]
                    else:
                        model = CAConfigModel
                    for position, part in enumerate(parts):
                        self.assertIsNotNone(model, f"{key}: {parts[position - 1]} is not a section")
                        names = [name for name in model.model_fields if fnmatch.fnmatchcase(name, part)]
                        self.assertTrue(names, f"{key}: no field {part} in {model.__name__}")
                        model = model_of(model.model_fields[names[0]].annotation) if len(names) == 1 else None

    def test_the_status_table_in_the_docs_is_current(self):
        from ..countries.ca.features import status_table

        text = (REPO / "docs" / "countries.md").read_text(encoding="utf-8")
        self.assertIn(status_table(), text, "run scripts/generate_country_status.py")


def _minimal(**changes) -> str:
    """:data:`MINIMAL_SPEC` with ``changes`` merged into its meta (``meta``), its person (``person``) or added at the
    top level (``events``)."""
    data = yaml.safe_load(MINIMAL_SPEC)
    data["meta"].update(changes.pop("meta", {}))
    data["people"][0].update(changes.pop("person", {}))
    data.update(changes)
    return yaml.safe_dump(data)


class TestEngineGaps(unittest.TestCase):
    """Mechanisms the Canadian features need from the engine. Each test is what a filled-in feature would rely on; one
    the engine does not provide yet is an expected failure (remove the mark when the engine closes the gap)."""

    def test_a_pension_split_election_reaches_the_pack(self):
        """The builder records a person's pension_split election on their Canadian profile, for its years."""
        fill(self, *MINIMAL_FEATURES)
        election = {"election": "pension_split", "person": "rae", "share_pct": "none", "from": 2027, "until": 2027}
        model = build(_minimal(tax_elections=[election]), seed=1, checks="strict")
        person = next(a for a in model.agents if isinstance(a, Person) and a.name == "Rae")
        self.assertIsInstance(person.profile("CA"), CAProfile)
        chosen = [person.profile("CA").election("pension_split", year, "auto") for year in (2026, 2027, 2028)]
        self.assertEqual(chosen, ["auto", "none", "auto"])

    def test_a_canadian_event_compiles(self):
        """The CA fragment's builder compiles hbp_withdrawal into an engine event in the event's month."""
        fill(self, *MINIMAL_FEATURES, "housing")
        rrsp = {"kind": "rrsp", "country": "CA", "id": "rrsp", "balance": 10000, "growth_pct": 0}
        accounts = [*yaml.safe_load(MINIMAL_SPEC)["people"][0]["accounts"], rrsp]
        event = {"action": "hbp_withdrawal", "person": "rae", "at": {"year": 2026, "month": 3}}
        event |= {"account": "rrsp", "amount": 1000, "home": "condo"}
        condo = {"kind": "home", "id": "condo", "name": "Condo", "purchase_price": 20000, "value_growth_pct": 0}
        condo["expenses"] = {"property_tax_pct": 0, "insurance_pct": 0}
        purchase = {"action": "buy_home", "person": "rae", "at": {"year": 2026, "month": 4}, "down_payment": 20000}
        purchase |= {"home": condo, "canada": {"first_time_buyer": False}}
        model = build(_minimal(person={"accounts": accounts}, events=[event, purchase]), seed=1, checks="strict")
        life_event = model.household.life_events.life_events[0]
        self.assertEqual(life_event.spec_source.action, "hbp_withdrawal")
        self.assertEqual(
            (life_event.year, life_event.month, life_event.name),
            (2026, 3, "Rae withdraws from an RRSP under the Home Buyers' Plan"),
        )
        model.run()
        self.assertEqual(model.household.items["rrsp"].balance, 9000)

    def test_a_registered_accounts_block_is_written_back(self):
        """``spec_from_model`` writes a country's block on a registered account back, as it does a job's or a home's."""
        from ..spec import spec_from_model

        fill(self, *MINIMAL_FEATURES)
        rrsp = {"kind": "rrsp", "country": "CA", "id": "rrsp", "balance": 10000, "growth_pct": 0}
        rrsp["canada"] = {"hbp_first_withdrawal": 2023, "hbp_balance": 15000}
        accounts = [*yaml.safe_load(MINIMAL_SPEC)["people"][0]["accounts"], rrsp]
        spec = spec_from_model(build(_minimal(person={"accounts": accounts}), seed=1, checks="strict"))
        (written,) = [account for account in spec.people[0].accounts if account.kind == "rrsp"]
        self.assertEqual(written.canada.hbp_balance, 15000)

    def test_a_us_tax_bill_paid_in_canadian_dollars_is_posted_in_them(self):
        """What the bank pays the IRS is what the ledger says left it, also when no account is in U.S. dollars."""
        fill(self, *MINIMAL_FEATURES)
        data = yaml.safe_load(_minimal(person={"citizenship": ["US", "CA"]}))
        data["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        data["people"][0]["accounts"][0]["balance"] = 2000000
        data["people"][0]["accounts"][0]["interest_pct"] = 50
        model = build(yaml.safe_dump(data), seed=1)
        model.run()
        irs = [entry for entry in model.ledger.entries if (entry.sink or "").startswith("IRS")]
        self.assertGreater(sum(entry.amount for entry in irs), 0)
        self.assertEqual([v for v in model.invariant_violations if "conservation" in str(v)], [])

    def test_nothing_is_withheld_from_a_withdrawal_within_a_rrifs_minimum(self):
        """No tax is withheld from what a RRIF pays toward the year's minimum, asked for or not."""
        fill(self, *MINIMAL_FEATURES)
        rrif = {"kind": "rrif", "country": "CA", "id": "rrif", "balance": 100000, "growth_pct": 0}
        accounts = [*yaml.safe_load(MINIMAL_SPEC)["people"][0]["accounts"], rrif]
        model = build(_minimal(person={"accounts": accounts}), seed=1, checks="strict")
        model.step()
        rae = model.household.people["rae"]
        model.household.items["rrif"].pay_out(1000)  # the minimum is 5,000
        self.assertEqual(rae.profile("CA").payments_for(2026).withheld, 0)

    def test_a_december_withdrawal_that_empties_an_account_pays_the_tax(self):
        """The withdrawals that pay the year's tax cover it when the first account runs out: the tax withheld from it never
        reaches the bank, so the next account is sized for that too."""
        from .test_ca_accounts import account
        from .test_ca_december_tax import interest, lived, penniless

        spec = penniless(account("rrsp", balance=5000), robins=[account("rrsp", balance=200000) | {"id": "robins"}])
        model = lived(spec, {(2026, 5): interest(60000), (2026, 6): interest(90000, "robin")})
        self.assertAlmostEqual(sum(person.debt for person in model.household.people.values()), 0, places=2)

    def test_the_closing_cash_check_knows_the_purchase(self):
        """The land transfer tax a cash-funded purchase is checked against is the one it pays: with Toronto's, and less a
        first-time buyer's refund."""
        from ..account.bank import BankAccount
        from ..housing.closing import closing_transfer_tax
        from ..housing.home import Home, HomeExpenses, HomePurchase
        from ..jurisdiction import Jurisdiction

        model = LifeModel(start_year=2026, end_year=2026, default_country="CA")
        ontario = {"jurisdiction": Jurisdiction("CA", "ON")}
        person = Person(Family(model), "Rae", age=40, retirement_age=65, spending=Spending(model, 0), **ontario)
        BankAccount(person, company="Community Bank", balance=1200000)
        # Ontario's tax on 500,000 is 6,475, and Toronto's the same (test_ca_housing.py).
        for municipality, first_time_buyer, tax in ((None, None, 6475), ("Toronto", None, 12950), (None, True, 2475)):
            purchase = HomePurchase(down_payment=500000)
            block = SimpleNamespace(municipality=municipality, first_time_buyer=first_time_buyer)
            purchase.country_blocks = {"CA": block}
            self.assertEqual(closing_transfer_tax(person, 500000, purchase=purchase), tax)
            home = Home(person, "Flat", 500000, expenses=HomeExpenses(model), purchase=purchase)
            self.assertEqual(CA_PROPERTY_RULES.transfer_tax(home, 500000).amount, tax)

    def test_a_child_added_in_the_run_has_the_benefits_left_of_the_year(self):
        """``Person.add_child`` tells each country's record, so the payments still to come count the child from the next month,
        as they do for a birth that the spec plans (``children[]`` with a later ``birth_year``)."""
        from ..jurisdiction import Jurisdiction

        def scheduled(add: bool) -> dict:
            model = LifeModel(start_year=2026, end_year=2027, default_country="CA")
            ontario = {"jurisdiction": Jurisdiction("CA", "ON")}
            person = Person(Family(model), "Rae", age=40, retirement_age=65, spending=Spending(model, 0), **ontario)
            for year in (2024, 2025):
                person.connect_country("CA").add_earlier_return(year, 0)
            model.step()
            if add:
                person.add_child("Kit")
            due: dict = {}
            for when, payments in model.scheduled_benefits.items():
                for _, one, _ in payments:
                    due[one.kind, when] = due.get((one.kind, when), 0.0) + one.amount
            return due

        without, found = scheduled(False), scheduled(True)
        self.assertEqual([when for kind, when in without if kind == "ccb"], [])
        self.assertEqual(
            sorted(when for kind, when in found if kind == "ccb"),
            [(2026, m) for m in range(3, 13)] + [(2027, m) for m in range(1, 7)],
        )

    def test_a_canadian_event_names_an_rrsp_of_its_person(self):
        event = {"action": "hbp_withdrawal", "person": "rae", "at": {"year": 2026}, "account": "bank", "amount": 1000}
        event["home"] = "condo"
        (finding,) = [f for f in validate_spec(loads(_minimal(events=[event]))) if f.code == "unknown_reference"]
        self.assertEqual(finding.path, "events[0].account")
        self.assertIn("'bank' is not an rrsp or spousal_rrsp account of rae", finding.message)

    def test_benefits_paid_through_the_return_reach_the_household(self):
        """A tax system's ``benefits()`` are scheduled once its year is settled and paid in their months (a CCB or
        GST/HST credit)."""
        from ..tax_system import ScheduledPayment

        def credit(system, units, year, household):
            return [ScheduledPayment("gst_credit", (year + 1, 7), 120.0, units[0].members[0].unique_id)]

        def bank_at_end(**parts) -> float:
            case = unittest.TestCase()
            fill(case, *MINIMAL_FEATURES, **parts)
            try:
                spec = _minimal(meta={"end_year": 2027})
                model = build(spec, seed=1, checks="strict")
                model.run()
                return next(a for a in model.agents if getattr(a, "company", None) == "Lakeshore Bank").balance
            finally:
                case.doCleanups()

        self.assertAlmostEqual(bank_at_end(gst_credit=credit) - bank_at_end(), 120.0, places=6)

    def test_a_sale_reaches_the_acb_pools_by_value(self):
        """Canada keeps its own basis (``keeps_basis``): a resident's purchases and sales reach ``record_basis`` as
        values (a ``BasisChange``), which the ACB pools record; the engine's sale gains are set aside on the return
        for the pools'."""
        from ..countries.ca.profile import ACBPools
        from ..tax_system import DISPOSED

        seen = []

        def record(pools, change):
            seen.append(change)

        fill(self, *MINIMAL_FEATURES, "non_registered_acb")
        patcher = mock.patch.object(ACBPools, "record", record)
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = _minimal(
            person={
                "spending": {"amount_annual": 40000, "growth_pct": 0},
                "accounts": [
                    {"kind": "bank", "id": "bank", "company": "Lakeshore Bank", "balance": 1000, "interest_pct": 0},
                    {"kind": "brokerage", "id": "fund", "company": "Lakeshore Funds", "balance": 100000},
                ],
            }
        )
        model = build(spec, seed=1, checks="strict")
        model.run()
        sales = [change for change in seen if change.kind == DISPOSED]
        self.assertTrue(sales)
        fund = next(a for a in model.agents if getattr(a, "company", None) == "Lakeshore Funds")
        self.assertTrue(all(change.account is fund and change.amount > 0 for change in sales))

    def test_a_household_canada_does_not_tax_is_not_reported_to_it(self):
        """Only systems connected to the account's owner are told of a change: a U.S. household's sales never reach
        Canada's pools, so Canada is never connected to it."""
        from ..countries.ca.profile import ACBPools

        seen = []
        patcher = mock.patch.object(ACBPools, "record", lambda pools, change: seen.append(change))
        patcher.start()
        self.addCleanup(patcher.stop)
        data = minimal()
        data["people"][0]["accounts"].append({"kind": "brokerage", "company": "Broker", "balance": 50_000})
        model = build(yaml.safe_dump(data), seed=1)
        model.run()
        self.assertEqual(seen, [])
        self.assertFalse(any("CA" in getattr(a, "profiles", {}) for a in model.agents))

    def test_the_household_pass_reaches_every_question_about_a_couples_returns(self):
        """A couple files two Canadian returns, so the household pass runs first and its answer for each return is
        that return's ``TaxInputs.household``: for the year-end tax and for the tax still unpaid that holds back
        optional payments alike."""
        seen = []

        def federal(system, member, year, income, inputs):
            seen.append(dict(inputs.household))
            return stub_federal_tax(system, member, year, income, inputs)

        def household_pass(system, units, year, inputs):
            return [{"return": member.name} for unit in units for member in unit.members]

        fill(self, *MINIMAL_FEATURES, federal_tax={"federal_tax": federal, "household_pass": household_pass})
        data = yaml.safe_load(_minimal())
        bank = {"kind": "bank", "id": "sam_bank", "company": "Lakeshore Bank", "balance": 1000, "interest_pct": 0}
        sam = dict(data["people"][0], id="sam", name="Sam", accounts=[bank])
        data["people"].append(sam)
        data["relationships"] = {"marriages": [{"spouses": ["rae", "sam"]}]}
        model = build(yaml.safe_dump(data), seed=1, checks="strict")
        model.step()
        from ..people.tax_unit import TaxUnit

        seen.clear()
        TaxUnit.for_member(model.household.people["rae"]).expected_unpaid_tax()
        self.assertEqual(sorted(entry["return"] for entry in seen), ["Rae", "Sam"])
        model.run()

    def test_a_canadian_household_needs_no_us_series(self):
        """Every model builds the U.S. year config each year; with no U.S. connection it is projected past the U.S.
        table by the reporting currency's inflation, so a Canadian household reporting in CAD needs no USD series."""
        fill(self, *MINIMAL_FEATURES)
        build(_minimal(meta={"end_year": 2027}), seed=1, checks="strict").run()

    def test_a_spec_can_claim_a_canadian_pension(self):
        """A claim_public_pension of ca_cpp gives the person a claim on it from the event's age."""
        fill(self, *MINIMAL_FEATURES)
        event = {"action": "claim_public_pension", "person": "rae", "at": {"year": 2026}, "program": "ca_cpp"}
        spec = _minimal(
            person={"public_pensions": [{"program": "ca_cpp", "statement_at_65_monthly": 900}]}, events=[event]
        )
        self.assertNotIn("unknown_reference", codes(validate_spec(loads(spec))))
        model = build(spec, seed=1, checks="strict")
        claim = model.household.people["rae"].public_pension("ca_cpp")
        self.assertIsInstance(claim, PublicPensionClaim)
        self.assertIs(claim.pension, CA_CPP)
        self.assertEqual(claim.claim_age, 70)


if __name__ == "__main__":
    unittest.main()
