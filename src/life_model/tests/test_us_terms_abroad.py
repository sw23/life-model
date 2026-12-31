# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A term of U.S. law in a household that the U.S. does not govern is refused where the engine would use it and give a wrong result, and
said to be unused where it changes nothing (``countries/us/spec.py``, :func:`~life_model.countries.us.spec.fields`)."""

import copy
import unittest
import warnings

import yaml

from ..api import build
from ..countries.us.spec import fields
from ..spec import HouseholdSpec, build_model, fragments, spec_from_model
from ..spec.validate import validate_spec

EXPENSES = {"property_tax_annual": 5000, "insurance_annual": 1500}
LOAN = {"original_amount": 475000, "rate_pct": 5, "term_years": 25, "origination": "2025-06", "schedule": "contract"}
OPTION = {"exercise_year": 2027, "exercise_cost": 10000, "value": 60000}
STUDENT = {
    "kind": "student",
    "id": "loan",
    "original_amount": 30000,
    "rate_pct": 6,
    "term_years": 10,
    "origination": "2024-01",
}
ACCOUNTS = [
    {"kind": "bank", "id": "bank", "balance": 60000, "interest_pct": 1},
    {"kind": "brokerage", "id": "fund", "balance": 50000},
]
CANADIAN, CITIZEN = "a Canadian in Ontario", "a U.S. citizen in Ontario"
READ, UNUSED, REFUSED = "read", "unused_field", "us_term_abroad"


def household(who: str = CANADIAN, **person) -> dict:
    """Pat, of 45, and their employer, with ``person``'s fields."""
    pat = {
        "id": "pat",
        "name": "Pat",
        "age": 45,
        "birth": "1980-06",
        "retirement_age": 65,
        "residency": [{"country": "CA", "province": "ON"}],
        "spending": {"amount_annual": 20000, "growth_pct": "economy"},
        "jobs": [{"id": "job", "company": "Example Analytics", "salary_annual": 90000, "raise_pct": "economy"}],
        "accounts": copy.deepcopy(ACCOUNTS),
        **copy.deepcopy(person),
    }
    meta = {"name": "t", "start_year": 2026, "end_year": 2027, "default_country": "CA"}
    spec = {"spec_version": 2, "meta": meta, "people": [pat]}
    if who == CITIZEN:
        pat["citizenship"] = ["CA", "US"]
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.35}}}}
    if who == "a resident of New York":
        del meta["default_country"]
        pat["residency"] = [{"state": "NY"}]
    return spec


def job(**fields) -> dict:
    return {"jobs": [{**household()["people"][0]["jobs"][0], **fields}]}


def account(**fields) -> dict:
    return {"accounts": [*ACCOUNTS, {"id": "more", **fields}]}


def bond(**fields) -> dict:
    return account(kind="fixed_income", face=100000, rate_pct=4, **{"instrument": "bond_fund", **fields})


def home(joint: dict | None = None, **mortgage) -> dict:
    house = {"kind": "home", "id": "home", "purchase_price": 500000, "purchase_year": 2025, "expenses": EXPENSES}
    return {"housing": [{**house, **(joint or {}), "mortgage": {**LOAN, **mortgage}}]}


def business(**fields) -> dict:
    return {"jobs": [{"kind": "self_employed", "id": "biz", "business": "Biz", "net_profit_annual": 90000, **fields}]}


def insurance(**fields) -> dict:
    return {"insurance": [{"kind": "health", "id": "plan", "premium_annual": 6000, **fields}]}


def gift(**fields) -> dict:
    return {"giving": [{"kind": "donation", "id": "gift", "charity": "Food Bank", "amount_annual": 1000, **fields}]}


#: Each field: how Pat's household gives it, its path, and what the validator says for a Canadian and for a U.S. citizen in Ontario.
CASES = {
    "iso": (
        job(stock_plan={"options": [{"kind": "iso", **OPTION}]}),
        "people[0].jobs[0].stock_plan.options[0].kind",
        REFUSED,
        REFUSED,
    ),
    "i_bond": (bond(instrument="i_bond"), "people[0].accounts[2].instrument", REFUSED, READ),
    "sstb": (business(sstb=True), "people[0].jobs[0].sstb", UNUSED, READ),
    "state_tax_exempt": (bond(state_tax_exempt=True), "people[0].accounts[2].state_tax_exempt", UNUSED, UNUSED),
    "tax_exempt": (bond(tax_exempt=True), "people[0].accounts[2].tax_exempt", UNUSED, READ),
    "marketplace": (
        insurance(marketplace={"slcsp_monthly": 500}),
        "people[0].insurance[0].marketplace",
        UNUSED,
        UNUSED,
    ),
    "acquisition_debt": (home(acquisition_debt=1000), "people[0].housing[0].mortgage.acquisition_debt", UNUSED, READ),
    "grandfathered_debt": (
        home(grandfathered_debt=9),
        "people[0].housing[0].mortgage.grandfathered_debt",
        UNUSED,
        READ,
    ),
    "pmi": (home(pmi=False), "people[0].housing[0].mortgage.pmi", UNUSED, UNUSED),
    "pmi_monthly": (home(pmi_monthly=150), "people[0].housing[0].mortgage.pmi_monthly", UNUSED, UNUSED),
    "upfront_insurance": (
        home(upfront_insurance=9000),
        "people[0].housing[0].mortgage.upfront_insurance",
        UNUSED,
        UNUSED,
    ),
    "community_property": (home({"community_property": True}), "people[0].housing[0].community_property", UNUSED, READ),
    "qualifying_payments": (
        {"debts": [{**STUDENT, "qualifying_payments": 30}]},
        "people[0].debts[0].qualifying_payments",
        UNUSED,
        UNUSED,
    ),
    "qcd": (gift(donation_type="qcd"), "people[0].giving[0].donation_type", UNUSED, READ),
    "tax_history.us": (
        {"tax_history": {"us": {"returns": [{"year": 2025, "tax": 9000}]}}},
        "people[0].tax_history.us",
        UNUSED,
        READ,
    ),
    # A loan's program decides its interest in deferment and what a death does to it, in any country.
    "loan_type": (
        {"debts": [{**STUDENT, "loan_type": "federal_subsidized"}]},
        "people[0].debts[0].loan_type",
        READ,
        READ,
    ),
}


def said(spec: dict, path: str) -> str:
    """What the validator says of the field at ``path``."""
    found = [f for f in validate_spec(spec) if f.path == path and f.code in (UNUSED, REFUSED)]
    if not found:
        return READ
    (one,) = found
    assert one.level == ("error" if one.code == REFUSED else "warning")
    return one.code


class TestATermOfUSLaw(unittest.TestCase):
    def test_each_field(self):
        for name, (person, path, canadian, citizen) in CASES.items():
            with self.subTest(name, who=CANADIAN):
                self.assertEqual(said(household(**person), path), canadian)
            with self.subTest(name, who=CITIZEN):
                self.assertEqual(said(household(CITIZEN, **person), path), citizen)
            with self.subTest(name, who="a resident of New York"):
                self.assertEqual(said(household("a resident of New York", **person), path), READ)

    def test_without_the_fields_nothing_is_said(self):
        for who in (CANADIAN, CITIZEN):
            spec = household(who, **home(), **insurance(), **bond(), **gift(), debts=[STUDENT])
            found = [f for f in validate_spec(spec) if f.code in (UNUSED, REFUSED)]
            self.assertEqual(found, [])

    def test_the_messages(self):
        for name, message in {
            "iso": "kind: iso is a term of the law of United States (US), and the job is in Canada (CA). An incentive stock "
            "option (IRC §422) is not income when it is exercised, and only a U.S. return has the minimum tax on it.",
            "i_bond": "instrument: i_bond is a term of the law of United States (US), and that country does not tax Pat. It is a U.S. "
            "savings bond, whose interest is not income until the bond is cashed.",
            "marketplace": "marketplace is not used: only the rules of United States (US) read it, and the policy is in Canada (CA). "
            "There is no premium tax credit, and the premium is paid a month at a time.",
            "qcd": "donation_type: qcd is not used: only the rules of United States (US) read it, and that country does not tax "
            "Pat. The gift is one of cash.",
            "state_tax_exempt": "state_tax_exempt is not used: only the rules of United States (US) read it, and Pat does not "
            "live there.",
        }.items():
            with self.subTest(name):
                person, path, *_ = CASES[name]
                (found,) = [f.message for f in validate_spec(household(**person)) if f.path == path]
                self.assertEqual(found, message)

    def test_fields_of_the_household_and_of_events(self):
        spec = household(**home())
        spec["meta"]["default_state"] = "NY"
        elections = ("foreign_earned_income_exclusion", "nonresident_spouse_as_resident", "married_filing_separately")
        spec["tax_elections"] = [{"election": name, "person": "pat"} for name in elections]
        at = {"year": 2027}
        funding = {"closing_costs": 0, "cash_floor": 0, "minimum_down_payment": 0, "mortgage_limit": 1000}
        funding |= {"rate_pct": 4, "term_years": 25, "pmi": False}
        cottage = {"kind": "home", "id": "cottage", "purchase_price": 1000, "expenses": {}}
        refinance = {"action": "refinance", "debt": "home", "rate_pct": 4, "term_years": 25}
        savings = {"kind": "fixed_income", "instrument": "i_bond", "face": 1, "rate_pct": 1}
        spec["events"] = [
            {"action": "buy_home", "person": "pat", "at": at, "home": cottage, "cash_funding": funding},
            {**refinance, "person": "pat", "at": at, "pmi": True, "costs": 10, "upfront_insurance": 5},
            {"action": "add_account", "person": "pat", "at": at, "account": savings},
        ]
        found = {f.path: f.code for f in validate_spec(spec) if f.code in (UNUSED, REFUSED)}
        self.assertEqual(
            found,
            {
                "meta.default_state": UNUSED,
                **{f"tax_elections[{k}].election": UNUSED for k in range(3)},
                "events[0].cash_funding.pmi": UNUSED,
                "events[1].pmi": UNUSED,
                "events[1].upfront_insurance": UNUSED,
                "events[2].account.instrument": REFUSED,
            },
        )

    def test_whoever_moves_to_the_united_states_later(self):
        person, path, *_ = CASES["acquisition_debt"]
        spec = household(**person)
        spec["events"] = [{"action": "move", "person": "pat", "at": {"year": 2027}, "country": "US", "state": "NY"}]
        self.assertEqual(said(spec, path), READ)

    def test_a_spouse_the_united_states_taxes(self):
        person, path, *_ = CASES["tax_exempt"]
        spec = household(CITIZEN)
        robin = {**household(**person)["people"][0], "id": "robin", "name": "Robin"}
        robin["accounts"] = [{**one, "id": f"{one['id']}_2"} for one in robin["accounts"]]
        spec["people"].append({**robin, "jobs": []})
        path = path.replace("people[0]", "people[1]")
        self.assertEqual(said(spec, path), UNUSED)
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        self.assertEqual(said(spec, path), READ)

    def test_the_list_is_the_one_of_the_docs(self):
        fragment = fragments.fragment_for("US")
        self.assertEqual(fragment.fields, fields())
        listed = {path.rpartition(".")[2] for path in fragment.legacy_fields}
        for name in ("marketplace", "acquisition_debt", "grandfathered_debt", "state_tax_exempt", "tax_exempt", "sstb"):
            self.assertIn(name, listed)


class TestWhatTheEngineDoes(unittest.TestCase):
    """What the refusals and the warnings rest on: the columns of a run with each term, against the same household without it."""

    def income_tax(self, spec: dict) -> list[int]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(spec), seed=1, check=False)
            result = model.run()
        return [round(amount) for amount in result.neutral_frame["Income Tax"]]

    @staticmethod
    def option(kind: str) -> dict:
        return job(stock_plan={"options": [{"kind": kind, **OPTION}]})

    def test_a_us_return_sees_the_option_of_a_citizen_and_a_canadian_one_never_does(self):
        plain = self.income_tax(household(CITIZEN))
        option = self.income_tax(
            household(CITIZEN, **job(stock_plan={"options": [{"kind": "iso", **OPTION, "value": 300000}]}))
        )
        self.assertGreater(option[1], plain[1])  # (the minimum tax on the spread)
        nothing, iso, nso = (
            self.income_tax(household(**({"jobs": job()["jobs"]} if kind is None else self.option(kind))))[1]
            for kind in (None, "iso", "nso")
        )
        self.assertLessEqual(iso, nothing)  # 50,000 that Canada taxes when the option is exercised
        self.assertGreater(nso, nothing + 10000)

    def test_a_program_of_student_loans_counts_in_any_country(self):
        def owed(loan_type: str) -> float:
            loan = {**STUDENT, "in_deferment": True, "deferment_until": 2027, "loan_type": loan_type}
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = build(yaml.safe_dump(household(debts=[loan])), seed=1)
                model.run()
            return model.household.items["loan"].principal

        self.assertLess(owed("federal_subsidized"), owed("federal_unsubsidized"))


class TestASavedHousehold(unittest.TestCase):
    def test_a_mortgage_renewed_or_refinanced_in_canada_has_no_us_debt(self):
        # The loan itself knows what part of it a U.S. return would deduct the interest of.
        spec = household(**home())
        spec["events"] = [
            {"action": "refinance", "person": "pat", "at": {"year": 2026, "month": 3}, "debt": "home", "rate_pct": 4}
            | {"term_years": 25, "cash_out": 10000}
        ]
        for who, expected in ((CANADIAN, None), (CITIZEN, True)):
            with self.subTest(who), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = build(yaml.safe_dump(household(who, **home()) | {"events": spec["events"]}), seed=1)
                for _ in range(6):
                    model.step()
                saved = spec_from_model(model)
                mortgage = saved.people[0].housing[0].mortgage
                self.assertEqual(mortgage.acquisition_debt is not None, bool(expected))
                self.assertEqual(mortgage.grandfathered_debt is not None, bool(expected))
                self.assertEqual([f for f in validate_spec(saved) if f.code == UNUSED], [])


if __name__ == "__main__":
    unittest.main()
