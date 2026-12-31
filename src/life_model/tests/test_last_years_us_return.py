# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. return of the year before the run (``people[].tax_history.us.returns``): what the estimated tax of the first year goes by
(IRC §6654(d)(1)(B)(ii) and (C); Form 2210 line 8). Each person's is the return they were on, so a joint one has the couple's whole
figures, on either of the two or the same on both."""

import copy
import unittest

import yaml
from pydantic import ValidationError

from ..api import build
from ..countries.us.profile import us_profile
from ..countries.us.tax.payments import EstimatedPayments
from ..spec import HouseholdSpec, dumps, loads, spec_from_model, validate_spec

HARBOR = {"policy": "safe_harbor"}
LAST = {"year": 2025, "tax": 8000, "agi": 60000}


def person(pid: str, *returns: dict, profit: float = 90_000, **more) -> dict:
    """A 46-year-old with a business, and their earlier returns."""
    history = {"tax_history": {"us": {"returns": list(returns)}}} if returns else {}
    return {
        "id": pid,
        "name": pid.title(),
        "age": 46,
        "birth": "1980-01",
        "gender": "other",
        "retirement_age": 70,
        "spending": {"amount_annual": 0, "growth_pct": 0},
        "jobs": [{"kind": "self_employed", "business": "Shop", "net_profit_annual": profit, "growth_pct": 0}],
        "accounts": [{"kind": "bank", "company": "Bank", "balance": 400_000, "interest_pct": 0}],
        **history,
        **more,
    }


def household(*people: dict, payers=("alex",), married: bool = False, policy: dict = HARBOR, **more) -> dict:
    spec = {
        "spec_version": 2,
        "meta": {"name": "last year", "start_year": 2026, "end_year": 2029, "default_state": "TX"},
        "people": list(people),
        "estimated_payments": [{"person": pid, **policy} for pid in payers],
        **more,
    }
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["alex", "blair"]}]}
    return spec


def first_year(spec: dict):
    """The model after its first year, and that year's returns by the names on them."""
    model = build(yaml.safe_dump(spec), seed=1)
    model.step_year()
    return model, {"+".join(r.member_names): r for r in model.tax_returns.values() if r.year == 2026}


def paid(spec: dict) -> dict[str, float]:
    return {names: round(r.estimated_tax_payments, 2) for names, r in first_year(spec)[1].items()}


def findings(spec: dict) -> list[tuple[str, str, str]]:
    codes = ("joint_return_differs", "safe_harbor_without_return", "duplicate_entry", "after_the_start")
    return [(f.level, f.code, f.path) for f in validate_spec(loads(yaml.safe_dump(spec))) if f.code in codes]


class TestWhatTheFirstYearGoesBy(unittest.TestCase):
    def test_a_single_person(self):
        """100% of last year's tax, 110% when its AGI was over $150,000."""
        for agi, expected in ((60_000, 8_000), (150_000, 8_000), (150_001, 8_800), (None, 8_000), (-5_000, 8_000)):
            with self.subTest(agi=agi):
                last = {"year": 2025, "tax": 8000} | ({} if agi is None else {"agi": agi})
                self.assertEqual(paid(household(person("alex", last))), {"Alex": expected})

    def test_the_policy_has_it(self):
        """The entry reaches the policy as its Python fields, for a policy with fixed quarters too."""
        for policy in (HARBOR, {"quarterly": 1_000}, {"policy": "current_year"}):
            with self.subTest(policy=policy):
                model = build(yaml.safe_dump(household(person("alex", LAST), policy=policy)), seed=1)
                expected = EstimatedPayments(**policy, prior_year_tax=8_000, prior_year_agi=60_000)
                self.assertEqual(us_profile(model.household.people["alex"]).estimated_payments, expected)

    def test_only_the_year_before_counts(self):
        older = {"year": 2024, "tax": 5_000, "agi": 50_000}
        self.assertEqual(paid(household(person("alex", older, LAST))), {"Alex": 8_000})
        self.assertEqual(paid(household(person("alex", older))), {"Alex": 0})
        self.assertEqual(paid(household(person("alex"))), {"Alex": 0})

    def test_a_joint_return_on_either_spouse_or_both(self):
        """It counts once, whole, whoever has it and whoever pays."""
        alex, blair = person("alex"), person("blair", profit=50_000)
        for holders in (["alex"], ["blair"], ["alex", "blair"]):
            for payers in (["alex"], ["blair"], ["alex", "blair"]):
                with self.subTest(holders=holders, payers=payers):
                    people = [
                        one | ({"tax_history": {"us": {"returns": [LAST]}}} if one["id"] in holders else {})
                        for one in (alex, blair)
                    ]
                    spec = household(*people, payers=payers, married=True)
                    self.assertEqual(findings(spec), [])
                    self.assertEqual(paid(spec), {"Alex+Blair": 8_000})

    def test_each_has_their_own_on_separate_returns(self):
        people = person("alex", LAST), person("blair", {"year": 2025, "tax": 3_000, "agi": 80_000}, profit=50_000)
        both = {"payers": ("alex", "blair")}
        separate = {"tax_elections": [{"election": "married_filing_separately", "person": "blair"}]}
        spec = household(*people, **both, **separate, married=True)
        self.assertEqual(findings(spec), [])
        # (On a separate return the 110% starts at $75,000.)
        self.assertEqual(paid(spec), {"Alex": 8_000, "Blair": 3_300})

    def test_a_wedding_in_the_first_year_goes_by_both(self):
        """Pub. 505, "2025 separate returns and 2026 joint return": both taxes, also of a spouse who pays no estimates."""
        people = person("alex", LAST), person("blair", {"year": 2025, "tax": 3_000, "agi": 30_000}, profit=50_000)
        wedding = {"action": "marry", "person": "alex", "spouse": "blair", "at": {"year": 2026, "month": 3}}
        for payers in (("alex",), ("alex", "blair")):
            with self.subTest(payers=payers):
                spec = household(*people, payers=payers, events=[wedding])
                self.assertEqual(findings(spec), [])
                self.assertEqual(paid(spec), {"Alex+Blair": 11_000})

    def test_the_penalty_of_somebody_with_tax_withheld(self):
        """Form 2210 asks for last year's tax whether or not anybody pays estimates: withholding that covers it leaves no
        penalty."""
        job = {
            "company": "Example Analytics",
            "salary_annual": 100_000,
            "payroll": {"withholding": {"wages_pct": 5}},
        }
        for last, penalty in ((4_000, False), (50_000, True)):
            with self.subTest(last=last):
                spec = household(person("alex", LAST | {"tax": last}, jobs=[job]))
                del spec["estimated_payments"]
                (filed,) = first_year(spec)[1].values()
                self.assertGreater(filed.total_tax - filed.federal_income_tax_withheld, 1_000)
                self.assertEqual(filed.estimated_tax_penalty > 0, penalty)


class TestWhatIsSaved(unittest.TestCase):
    def saved(self, spec: dict, months: int):
        model = build(yaml.safe_dump(spec), seed=1)
        for _ in range(months):
            model.step()
        return model, spec_from_model(model)

    def returns(self, spec: HouseholdSpec) -> dict:
        return {
            p.id: [(r.year, r.tax, r.agi) for r in p.tax_history.us.returns]
            for p in spec.people
            if p.tax_history is not None and p.tax_history.us.returns
        }

    def test_the_given_ones_come_back(self):
        older = {"year": 2023, "agi": 50_000}
        for months in (0, 5):
            for payers in (("alex",), ()):
                with self.subTest(months=months, payers=payers):
                    _, saved = self.saved(household(person("alex", older, LAST), payers=payers), months)
                    self.assertEqual(self.returns(saved), {"alex": [(2023, None, 50_000), (2025, 8_000, 60_000)]})

    def test_the_last_return_of_the_run_is_added(self):
        for payers in (("alex",), ()):
            for months in (12, 15):
                with self.subTest(payers=payers, months=months):
                    model, saved = self.saved(household(person("alex", LAST), payers=payers), months)
                    tax, agi = us_profile(model.household.people["alex"]).last_year_for_estimates(2027)
                    self.assertEqual(self.returns(saved), {"alex": [(2025, 8_000, 60_000), (2026, tax, agi)]})
                    self.assertEqual(findings(yaml.safe_load(dumps(saved))), [])

    def test_somebody_who_neither_pays_nor_gave_one_has_none(self):
        _, saved = self.saved(household(person("alex"), payers=()), 12)
        self.assertIsNone(saved.people[0].tax_history)

    def test_a_couple(self):
        """The joint return is on each spouse who pays, whole."""
        people = person("alex", LAST), person("blair", profit=50_000)
        spec = household(*people, payers=("alex", "blair"), married=True)
        model, saved = self.saved(spec, 12)
        ((_, filed),) = [(k, r) for k, r in model.tax_returns.items() if r.year == 2026]
        for returns in self.returns(saved).values():
            self.assertEqual(returns[-1], (2026, filed.tax_for_estimates, filed.agi))
        self.assertEqual(set(self.returns(saved)), {"alex", "blair"})
        self.assertEqual(findings(yaml.safe_load(dumps(saved))), [])
        again = build(dumps(saved), seed=1)
        for one in (model, again):
            one.step_year()
        paid = [
            next(r for r in m.tax_returns.values() if r.year == 2027).estimated_tax_payments for m in (model, again)
        ]
        self.assertAlmostEqual(*paid, places=2)

    def test_two_policies_that_differ(self):
        """A couple built in Python whose policies give two figures for their joint return: the saved one is the one the run goes
        by."""
        model = build(yaml.safe_dump(household(person("alex"), person("blair"), payers=(), married=True)), seed=1)
        for pid, tax in (("blair", 3_000), ("alex", 8_000)):
            payer = us_profile(model.household.people[pid])
            payer.estimated_payments = EstimatedPayments(policy="safe_harbor", prior_year_tax=tax)
        saved = spec_from_model(model)
        self.assertEqual(self.returns(saved), {pid: [(2025, 8_000, None)] for pid in ("alex", "blair")})
        again = build(dumps(saved), seed=1)
        for one in (model, again):
            one.step_year()
            self.assertAlmostEqual(next(iter(one.tax_returns.values())).estimated_tax_payments, 8_000, places=2)

    def test_a_wedding_earlier_in_the_first_year(self):
        """Saved after it, the household says what the couple's first joint return goes by: both taxes, and the higher AGI."""
        people = person("alex", LAST), person("blair", {"year": 2025, "tax": 3_000, "agi": 30_000}, profit=50_000)
        wedding = {"action": "marry", "person": "alex", "spouse": "blair", "at": {"year": 2026, "month": 2}}
        spec = household(*people, payers=("alex", "blair"), events=[wedding])
        _, saved = self.saved(spec, 3)
        self.assertEqual(self.returns(saved), {pid: [(2025, 11_000, 60_000)] for pid in ("alex", "blair")})
        self.assertEqual(findings(yaml.safe_load(dumps(saved))), [])


class TestTheFindings(unittest.TestCase):
    def test_a_joint_return_with_two_figures(self):
        for name, other in (("tax", {"tax": 3_000}), ("agi", {"agi": 30_000}), ("no agi", {"agi": None})):
            with self.subTest(name=name):
                spec = household(person("alex", LAST), person("blair", LAST | other), married=True)
                ((*found, path),) = findings(spec)
                self.assertEqual(
                    (found, path), (["error", "joint_return_differs"], "people[1].tax_history.us.returns[0]")
                )
                (finding,) = [f for f in validate_spec(spec) if f.code == "joint_return_differs"]
                self.assertIn("people[0].tax_history.us.returns[0]", finding.message)
                for who in ("Alex", "Blair"):
                    self.assertIn(who, finding.message)

    def test_the_years_a_couple_files_separately(self):
        """An election of the first year makes them two returns; one for later years does not."""
        people = person("alex", LAST), person("blair", LAST | {"tax": 3_000})
        for years, differs in (({}, False), ({"until": 2026}, False), ({"from": 2027}, True), ({"until": 2025}, True)):
            with self.subTest(years=years):
                elected = [{"election": "married_filing_separately", "person": "alex", **years}]
                spec = household(*people, married=True, tax_elections=elected)
                self.assertEqual("joint_return_differs" in {code for _, code, _ in findings(spec)}, differs)

    def test_whole_dollars_agree(self):
        spec = household(person("alex", LAST), person("blair", LAST | {"tax": 8_000.4}), married=True)
        self.assertEqual(findings(spec), [])

    def test_the_years(self):
        where = "people[0].tax_history.us.returns"
        spec = household(person("alex", LAST, LAST | {"tax": 1}, LAST | {"year": 2026}))
        self.assertEqual(
            findings(spec),
            [
                ("error", "duplicate_entry", f"{where}[1].year"),
                ("error", "after_the_start", f"{where}[2].year"),
            ],
        )

    def test_a_safe_harbor_without_last_years_return(self):
        """It has nothing to go by, so it pays nothing in the first year."""
        older = LAST | {"year": 2024}
        without_tax = {"year": 2025, "agi": 60_000}
        for returns in ([], [older], [without_tax]):
            with self.subTest(returns=returns):
                spec = household(person("alex", *returns))
                self.assertEqual(findings(spec), [("warning", "safe_harbor_without_return", "estimated_payments[0]")])
                (finding,) = [f for f in validate_spec(spec) if f.code == "safe_harbor_without_return"]
                self.assertIn("people[0].tax_history.us.returns", finding.fix)
                self.assertIn("2025", finding.fix)
        for policy in ({"quarterly": 500}, {"policy": "current_year"}):
            self.assertEqual(findings(household(person("alex"), policy=policy)), [])
        spec = household(person("alex"), person("blair", LAST))
        self.assertEqual([code for _, code, _ in findings(spec)], ["safe_harbor_without_return"])

    def test_an_entry_says_something(self):
        with self.assertRaisesRegex(ValidationError, "give its tax, its agi or both"):
            HouseholdSpec.model_validate(household(person("alex", {"year": 2025})))

    def test_the_policy_has_no_such_fields(self):
        spec = household(person("alex"))
        old = copy.deepcopy(spec)
        old["estimated_payments"][0]["prior_year_tax"] = 8_000
        with self.assertRaisesRegex(ValueError, r"prior_year_tax.*tax_history\.us\.returns\[0\].*life-model migrate"):
            loads(yaml.safe_dump(old))


if __name__ == "__main__":
    unittest.main()
