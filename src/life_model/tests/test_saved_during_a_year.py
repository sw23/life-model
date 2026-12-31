# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved part-way through a year goes on with the year: its ``year_to_date`` blocks say what it earned, paid,
contributed and gave in the months before, so the year's return covers all of it, its limits count what went in, and what is
done once a year is not done twice. A household that is described in July can say the same from its statements.
"""

import unittest

from ..countries.us.profile import us_profile
from ..model import LifeModel
from ..spec import HouseholdSpec, build_model, canonical, dumps, loads, spec_from_model
from ..spec import year_to_date as blocks
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person

W4 = {"withholding": "w4_default"}


def _owed(amount: float, rate_pct: float, months: int, paid: int) -> float:
    """The balance of a level-payment loan after ``paid`` payments."""
    rate = rate_pct / 1200
    return amount * ((1 + rate) ** months - (1 + rate) ** paid) / ((1 + rate) ** months - 1)


def codes(spec: dict) -> set[str]:
    return {finding.code for finding in validate_spec(HouseholdSpec.model_validate(spec))}


class TestTheYearsTaxes(SavedHouseholdCase):
    def test_a_salary_taxed_in_december(self):
        life = {"kind": "life", "policy": "term", "death_benefit": 500_000, "premium_monthly": 300, "term_years": 20}
        john = person("John", "1984-06", [bank(80_000)], jobs=[job(120_000)], insurance=[life])
        saved = self.assert_goes_on(household(john, end=2028), 1, 6, 11, 18)
        # The pay stub gives the wages, and the interest is one entry for the whole period.
        (entry,), stub = saved[6].people[0].year_to_date.income, saved[6].people[0].jobs[0].year_to_date
        self.assertEqual((entry.type, entry.item, entry.month, entry.details), ("interest", "john_payer1", None, None))
        self.assertAlmostEqual(stub.gross_pay, 60_000)
        self.assertEqual((stub.plan_pay, stub.payroll_wages, stub.supplemental_wages), (None, None, None))

    def test_withholding_and_an_additional_medicare_tax(self):
        john = person("John", "1984-06", jobs=[job(260_000, bonus_pct=10, payroll=W4)])
        saved = self.assert_goes_on(household(john, end=2028, state="CA"), 6, 11, 18)
        block = saved[11].people[0].year_to_date.us
        self.assertEqual([one.employer for one in block.withheld], ["Example Analytics"])
        self.assertIsNone(block.additional_medicare_withheld)  # it follows from the pay: 0.9% of 264,333 over 200,000
        loaded = us_profile(build_model(saved[11]).household.people["john"]).tax_payments[2026]
        self.assertAlmostEqual(loaded.additional_medicare_withheld, 0.009 * 64_333.33, places=2)

    def test_estimated_tax_of_a_business(self):
        business = {"kind": "self_employed", "id": "job", "business": "Example Analytics", "net_profit_annual": 120_000}
        accounts = [bank(80_000), {"kind": "traditional_ira", "id": "ira", "balance": 50_000, "growth_pct": 5}]
        john = person(
            "John", "1970-06", accounts, jobs=[business], contribution_plans=[{"account": "ira", "profit_pct": 15}]
        )
        paid = {"person": "john", "policy": "safe_harbor", "prior_year_tax": 24_000, "prior_year_agi": 110_000}
        saved = self.assert_goes_on(household(john, end=2028, state="CA", estimated_payments=[paid]), 5, 7, 18)
        self.assertEqual(sorted(saved[7].people[0].year_to_date.us.estimated_payments), [1, 2])

    def test_a_business_with_a_loss(self):
        """A business spends the year at a loss, and another person has one whose plan takes a part of its profit."""
        losing = {"kind": "self_employed", "id": "job", "business": "Example Analytics"}
        losing |= {"gross_receipts_annual": 30_000, "expenses_annual": 90_000}
        john = person("John", "1975-06", [bank(300_000)], jobs=[losing])
        solo = {"kind": "self_employed", "id": "shop", "business": "Bargain Ben", "net_profit_annual": 90_000}
        plan = {"kind": "401k", "id": "solo", "job": "shop", "pretax_balance": 5_000, "pretax_contrib_pct": 10}
        jane = person("Jane", "1976-06", [bank(), plan], jobs=[solo])
        jane["contribution_plans"] = [{"account": "solo", "profit_pct": 10}]
        saved = self.assert_goes_on(household(john, jane, married=True, end=2028, state="CA"), 1, 6, 11, 18)
        (business,) = saved[6].people[0].jobs
        self.assertAlmostEqual(business.year_to_date.net_profit, -30_000)

    def test_a_home_its_debts_and_its_gifts(self):
        mortgage = {
            "original_amount": 900_000,
            "rate_pct": 6.5,
            "term_years": 30,
            "origination": "2025-03",
            "pmi": True,
        }
        home = {
            "kind": "home",
            "id": "home",
            "purchase_price": 1_000_000,
            "mortgage": mortgage,
            "expenses": {"property_tax_pct": 1.5, "improvement_annual": 1_200},
        }
        line = {"kind": "heloc", "home": "home", "credit_limit": 50_000, "balance": 20_000, "rate_pct": 8}
        gift = {"kind": "donation", "charity": "Community Food Bank", "amount_annual": 12_000}
        john = person("John", "1980-06", jobs=[job(240_000)], housing=[home], debts=[line], giving=[gift])
        saved = self.assert_goes_on(household(john, end=2028, state="CA"), 1, 6, 11)
        # What the mortgage was paid follows from its schedule, and the property tax from the year's.
        (owned,) = saved[6].people[0].housing
        self.assertEqual((set(owned.mortgage.year_to_date.figures()), owned.year_to_date), ({"insurance_paid"}, None))
        loan = build_model(saved[6]).household.items["home"].mortgage
        # 900,000 at 6.5% from March 2025: of the payments of 5,688.61, January's to June's (the 10th to the 15th).
        self.assertEqual(sorted(start.month for start in loan.lien.month_starts), [1, 2, 3, 4, 5, 6])
        self.assertAlmostEqual(loan.lien.month_starts[0].balance, _owed(900_000, 6.5, 360, 9), places=2)

    def test_a_loan_that_was_not_paid_as_scheduled(self):
        """A refinance in the year, and a payment ahead: the balances are the run's, not the schedule's."""
        loan = {"original_amount": 900_000, "rate_pct": 7, "term_years": 30, "origination": "2024-03"}
        home = {"kind": "home", "id": "home", "purchase_price": 1_000_000, "mortgage": loan, "expenses": {}}
        john = person("John", "1980-06", [bank(300_000)], jobs=[job(240_000)], housing=[home])
        refinance = event("refinance", "john", 2026, 5, debt="home", rate_pct=5, term_years=20, costs=8_000)
        saved = self.assert_goes_on(household(john, end=2028, state="CA", events=[refinance]), 3, 6, 11)
        self.assertIsNone(saved[3].people[0].housing[0].mortgage.year_to_date.balances)
        self.assertEqual(len(saved[11].people[0].housing[0].mortgage.year_to_date.balances), 11)

    def test_a_gift_to_a_donor_advised_fund(self):
        """60,000 given in March is deducted on the year's return, also on the last one of a donor who dies in the year."""
        fund = {"kind": "daf", "id": "fund", "name": "Giving Fund", "balance": 20_000}
        gift = event("contribute", "john", 2026, 3, account="fund", amount=60_000)
        john = person("John", "1970-06", [bank(200_000), fund], jobs=[job(200_000)])
        saved = self.assert_goes_on(household(john, end=2028, state="CA", events=[gift]), 2, 3, 7, 11, 13)
        self.assertEqual(saved[7].people[0].accounts[-1].year_to_date.contributed, 60_000)
        jane = person("Jane", "1972-05", spend=20_000)
        spec = household(john, jane, married=True, end=2028, state="CA", events=[gift, event("die", "john", 2026, 8)])
        self.assert_goes_on(spec, 7, 8, 11)

    def test_a_couple_with_a_child_in_care(self):
        child = {"name": "Kit", "birth_year": 2021, "birth_month": 6, "care_expenses_annual": 9_000}
        john = person("John", "1984-06", jobs=[job(95_000, payroll={**W4, "dependent_care_fsa_annual": 5_000})])
        john["children"] = [child]
        jane = person("Jane", "1985-06", jobs=[job(85_000, id="job2", company="Bargain Ben", payroll=W4)], spend=20_000)
        self.assert_goes_on(household(john, jane, married=True, end=2028, state="CA"), 6, 11)


class TestTheYearsLimits(SavedHouseholdCase):
    @staticmethod
    def wages(spec: HouseholdSpec) -> "list | None":
        income = spec.people[0].year_to_date.income or ()
        return [entry for entry in income if entry.type == "wages"] or None

    def test_contributions_to_an_ira_and_an_hsa(self):
        accounts = [
            bank(50_000),
            {"kind": "traditional_ira", "id": "ira", "balance": 1_000, "growth_pct": 5},
            {"kind": "hsa", "id": "hsa", "balance": 1_000, "growth_pct": 5},
        ]
        plans = [{"account": "ira", "max_out": True}, {"account": "hsa", "max_out": True}]
        john = person("John", "1984-06", accounts, jobs=[job(60_000)], contribution_plans=plans)
        saved = self.assert_goes_on(household(john, end=2028), 1, 6, 18)
        ira = next(a for a in saved[6].people[0].accounts if a.kind == "traditional_ira")
        self.assertAlmostEqual(ira.year_to_date.contributed, 3_750)  # half of 7,500

    def test_plans_of_a_yearly_amount(self):
        """A plan goes on with what is left of its yearly amount, as one up to the limit does."""
        accounts = [
            bank(150_000),
            {"kind": "traditional_ira", "id": "ira", "balance": 1_000, "growth_pct": 5},
            {"kind": "roth_ira", "id": "roth", "balance": 1_000, "growth_pct": 5},
            {"kind": "hsa", "id": "hsa", "balance": 1_000, "growth_pct": 5},
            {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 1_000, "growth_pct": 5},
        ]
        plans = [
            {"account": "ira", "amount_annual": 2_400},
            {"account": "roth", "max_out": True},
            {"account": "hsa", "amount_annual": 3_000, "source": "payroll"},
            {"account": "plan", "amount_annual": 9_000, "source": "payroll", "bucket": "roth"},
        ]
        john = person("John", "1984-06", accounts, jobs=[job(140_000)], contribution_plans=plans)
        saved = self.assert_goes_on(household(john, end=2028), 5, 6, 7, 11)
        given = {one.account: one.year_to_date for one in saved[6].people[0].contribution_plans}
        self.assertEqual((given["ira"], given["roth"]), (None, None))  # as the accounts have it
        self.assertIsNone(given["hsa"])  # out of the pay: the pay stub has it

    def test_an_ira_with_after_tax_money(self):
        """Form 8606 takes the whole year's distributions, conversions and nondeductible contributions together."""
        accounts = [
            bank(20_000),
            {
                "kind": "traditional_ira",
                "id": "ira",
                "balance": 300_000,
                "nondeductible_basis": 60_000,
                "growth_pct": 5,
            },
            {"kind": "roth_ira", "id": "roth", "balance": 1_000, "growth_pct": 5},
            {
                "kind": "401k",
                "id": "plan",
                "job": "job",
                "pretax_balance": 5_000,
                "pretax_contrib_pct": 5,
                "growth_pct": 5,
            },
        ]
        john = person("John", "1963-06", accounts, jobs=[job(160_000)], spend=210_000)
        john |= {
            "contribution_plans": [{"account": "ira", "amount_annual": 6_000}],
            "roth_conversion": {"amount_annual": 9_000, "source": "ira", "target": "roth"},
        }
        saved = self.assert_goes_on(household(john, end=2027), 6, 11, 18)
        block = next(one for one in saved[6].people[0].accounts if one.kind == "traditional_ira").year_to_date
        self.assertEqual(block.basis_at_year_start, 60_000)
        self.assertGreater(block.basis_recovered, 0)

    def test_deferrals_and_their_match(self):
        plan = {
            "kind": "401k",
            "id": "plan",
            "job": "job",
            "pretax_contrib_pct": 30,
            "match_tiers": [{"match_pct": 50, "up_to_pay_pct": 6}],
            "growth_pct": 5,
        }
        john = person("John", "1984-06", [bank(), plan], jobs=[job(150_000, bonus_pct=10)])
        saved = self.assert_goes_on(household(john, end=2028), 4, 7, 11)
        self.assertEqual(saved[11].people[0].jobs[0].year_to_date.items["pretax"], 24_500)  # the 402(g) limit of 2026
        # Up to the limit the pay stub gives each month's wages, March's with the bonus; from then on they are listed.
        self.assertIsNone(self.wages(saved[4]))
        self.assertEqual(len(self.wages(saved[11])), 11)
        loaded = us_profile(build_model(saved[11]).household.people["john"])
        self.assertEqual(loaded.elective_deferrals_ytd, 24_500)

    def test_a_retiree_without_pay_contributes_nothing(self):
        """The compensation test of an IRA counts the months before the save (IRC §219(b)(1)(B))."""
        accounts = [bank(200_000), {"kind": "traditional_ira", "id": "ira", "balance": 1_000, "growth_pct": 0}]
        john = person(
            "John", "1960-01", accounts, spend=10_000, contribution_plans=[{"account": "ira", "max_out": True}]
        )
        self.assert_goes_on(household(john, end=2028), 6, 18)

    def test_a_required_minimum_distribution(self):
        accounts = [
            bank(80_000),
            {"kind": "traditional_ira", "id": "ira", "balance": 900_000, "growth_pct": 5},
            {"kind": "401k", "id": "plan", "pretax_balance": 200_000, "growth_pct": 5},
        ]
        gift = {"kind": "donation", "charity": "Community Food Bank", "amount_annual": 12_000, "donation_type": "qcd"}
        john = person("John", "1951-06", accounts, spend=60_000, giving=[gift])
        saved = self.assert_goes_on(household(john, end=2028, state="CA"), 1, 6, 11)
        ira = next(a for a in saved[6].people[0].accounts if a.kind == "traditional_ira")
        self.assertEqual(ira.year_to_date.opening_balance, 900_000)
        self.assertGreater(ira.year_to_date.minimum_due, 0)  # less than 900,000 gives: the gift met a part of it
        plan = next(a for a in saved[6].people[0].accounts if a.kind == "401k")
        self.assertEqual(set(plan.year_to_date.figures()), {"opening_balance"})  # the rest follows from the income
        loaded = build_model(saved[6])
        loaded.checks = "strict"  # (the check of the minimum counts what was paid before the save)
        loaded.run()

    def test_the_earnings_test_of_the_year(self):
        entry = {
            "program": "social_security",
            "claim_age": 63,
            "pia_override_monthly": 2_600,
            "fra_from_birth_year": True,
        }
        john = person("John", "1963-03", public_pensions=[entry], jobs=[job(60_000)], retire=70)
        self.assert_goes_on(household(john, end=2029), 6, 11, 18)


class TestAStartInJuly(SavedHouseholdCase):
    """What somebody who describes the household in July has at hand."""

    def worker(self, **fields) -> dict:
        john = person("John", "1984-06", jobs=[job(120_000)], **fields)
        john["age"] = 42
        spec = household(john, end=2027)
        spec["meta"]["start"] = "2026-07"
        return spec

    def tax(self, spec: dict) -> float:
        return build_model(HouseholdSpec.model_validate(spec)).run().tax_returns[2026].total_tax

    def test_the_return_is_the_whole_years(self):
        wages = {"type": "wages", "amount": 10_000, "payroll_wages": 10_000, "source": "wages", "item": "job"}
        income = [{**wages, "month": month} for month in range(1, 7)]
        half = self.worker()
        whole = self.worker(year_to_date={"income": income})
        january = self.worker()
        del january["meta"]["start"]
        january["people"][0] |= {"age": 41, "accounts": [bank(interest_pct=0)]}
        for spec in (half, whole):
            spec["people"][0]["accounts"] = [bank(interest_pct=0)]
        self.assertAlmostEqual(self.tax(whole), self.tax(january), places=2)
        self.assertLess(self.tax(half), self.tax(january) / 2)

    def test_an_empty_block_is_a_year_without_income(self):
        model = build_model(HouseholdSpec.model_validate(self.worker(year_to_date={})))
        self.assertEqual((model.months_in_year(), model.is_year_start), (12, False))
        self.assertEqual(build_model(HouseholdSpec.model_validate(self.worker())).months_in_year(), 6)

    def test_what_the_validator_says(self):
        self.assertNotIn("year_to_date_missing", codes(self.worker(year_to_date={})))
        spec = self.worker(year_to_date={})
        spec["people"].append(person("Jane", "1985-06") | {"age": 41})
        self.assertIn("year_to_date_missing", codes(spec))
        august = {"income": [{"type": "wages", "month": 8, "amount": 1}]}
        self.assertIn("year_to_date_month", codes(self.worker(year_to_date=august)))
        unknown = {"income": [{"type": "wages", "month": 5, "amount": 1, "item": "shop"}]}
        self.assertIn("unknown_reference", codes(self.worker(year_to_date=unknown)))
        spec = self.worker(year_to_date={})
        del spec["meta"]["start"]
        self.assertIn("year_to_date_without_months", codes(spec))

    def test_a_start_in_july_saved_in_october(self):
        """The first year stays a part year, of the months from July on."""
        saved = self.assert_goes_on(self.worker(), 3)
        self.assertEqual((saved[3].meta.start, saved[3].meta.year_to_date_from), ("2026-10", 7))

    def test_saved_before_it_runs(self):
        """A household with the blocks reads back as it was given."""
        contributed = [{"kind": "roth_ira", "id": "roth", "balance": 9_000, "year_to_date": {"contributed": 3_000}}]
        spec = self.worker(year_to_date={"us": {"withheld": [{"employer": "Example Analytics", "federal": 9_000}]}})
        spec["people"][0]["accounts"] += contributed
        spec["people"][0]["jobs"][0]["year_to_date"] = {"gross_pay": 60_000}
        given = canonical(HouseholdSpec.model_validate(spec))
        self.assertEqual(dumps(spec_from_model(build_model(given))), dumps(loads(dumps(given))))


class TestTheEngine(unittest.TestCase):
    def test_a_year_under_way(self):
        model = LifeModel(start_year=2026, start_month=7, end_year=2027)
        self.assertEqual((model.months_in_year(), model.first_month_of_year), (6, 7))
        model.resume_year()
        self.assertEqual(
            (model.months_in_year(), model.first_month_of_year, model.simulated_months_in(2026)), (12, 1, 6)
        )
        for months in (0, 7):
            with self.assertRaises(ValueError):
                model.resume_year(months)

    def test_every_block_is_on_a_model_that_leaves_it_out_when_unset(self):
        from ..spec import schema

        for name in blocks.BLOCKS:
            with self.subTest(model=name):
                self.assertIn("year_to_date", getattr(schema, name)._OMIT_WHEN_NONE)


if __name__ == "__main__":
    unittest.main()
