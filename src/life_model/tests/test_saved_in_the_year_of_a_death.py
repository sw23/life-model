# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household saved later in the year of a death still has the last return of the person who died to settle in December
(``relationships.final_returns``)."""

import unittest

from ..spec import HouseholdSpec
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person

GIFT = {"kind": "donation", "charity": "Community Food Bank", "amount_annual": 24_000}


class TestALastReturn(SavedHouseholdCase):
    def test_a_joint_return_with_the_survivor(self):
        john = person("John", "1958-03", [bank(50_000)], jobs=[job(120_000)], retire=70, giving=[GIFT])
        jane = person("Jane", "1960-05", spend=20_000)
        spec = household(john, jane, married=True, end=2028, state="CA", events=[event("die", "john", 2026, 9)])
        saved = self.assert_goes_on(spec, 8, 9, 11, 12)
        self.assertIsNone(saved[8].relationships.final_returns)
        self.assertIsNone(saved[12].relationships.final_returns)
        (final,) = saved[9].relationships.final_returns
        self.assertEqual((final.died, final.settled_by, final.spouse), ("2026-09", "jane", "jane"))
        self.assertEqual((final.person.accounts, final.person.jobs), ([], []))
        wages = sum(one.amount for one in final.person.year_to_date.income if one.type == "wages")
        self.assertAlmostEqual(wages, 90_000)

    def test_a_return_of_ones_own_that_an_heir_settles(self):
        john = person("John", "1950-03", [bank(50_000)], jobs=[job(90_000)], retire=80)
        jane = person("Jane", "1980-05", jobs=[job(40_000, id="other", company="Bargain Ben")])
        saved = self.assert_goes_on(household(john, jane, end=2028, events=[event("die", "john", 2026, 9)]), 9, 11)
        self.assertIsNone(saved[9].relationships.final_returns[0].spouse)

    def test_a_survivor_who_marries_again_in_the_year(self):
        john = person("John", "1958-03", [bank(50_000)], jobs=[job(120_000)], retire=70)
        jane, morgan = person("Jane", "1960-05", spend=20_000), person("Morgan", "1961-05")
        events = [event("die", "john", 2026, 3), event("marry", "jane", 2026, 7, spouse="morgan")]
        spec = household(john, jane, morgan, married=True, end=2028, events=events)
        self.assert_goes_on(spec, 5, 8, 11)
        # From the year after the death, the new couple files jointly and pays each budget once: 20,000 and 30,000.
        model, _ = self.saves(spec)
        frame = model.result().model_frame.set_index("Year")
        self.assertAlmostEqual(frame.at[2027, "Spending"], 50_000)
        self.assertEqual(
            [one.filing_status for one in model.tax_returns.values() if one.year == 2027], ["MARRIED_FILING_JOINTLY"]
        )

    def test_a_home_and_loans_that_passed_to_an_heir(self):
        """The interest and property tax John had paid by the death are on his last return, what is paid after it on that of
        Jane, his heir, and nobody deducts the interest she pays on a student loan that he took out (26 CFR 1.221-1(b)(1))."""
        home = {
            "kind": "home",
            "id": "house",
            "purchase_price": 900_000,
            "purchase_year": 2020,
            "current_value": 950_000,
        }
        home |= {"expenses": {"property_tax_pct": 1.2}}
        home |= {"mortgage": {"original_amount": 700_000, "rate_pct": 6, "term_years": 30, "origination": "2020-03"}}
        loan = {"kind": "student", "original_amount": 40_000, "rate_pct": 5, "term_years": 10, "origination": "2024-01"}
        debts = [loan | {"loan_type": "private"}]
        john = person("John", "1950-06", [bank(500_000)], jobs=[job(80_000)], retire=80, housing=[home], debts=debts)
        jane = person("Jane", "1985-06", [bank(200_000)], jobs=[job(75_000, id="other", company="Bargain Ben")])
        spec = household(john, jane, end=2028, state="CA", events=[event("die", "john", 2026, 5)])
        saved = self.assert_goes_on(spec, 4, 5, 8, 11, 18)
        late = saved[8].relationships.final_returns[0].person.year_to_date
        self.assertEqual([(one.month, len(one.mortgage.balances)) for one in late.homes_sold], [(5, 4)])
        self.assertGreater(late.us.student_loan_interest, 500)
        self.assertTrue(saved[18].people[0].debts[0].inherited)
        self.assert_goes_on(spec | {"relationships": {"marriages": [{"spouses": ["john", "jane"]}]}}, 5, 8, 18)

    def test_somebody_with_standing_policies(self):
        """A plan, a yearly sweep and a Roth conversion are on accounts that the heir has now."""
        accounts = [
            bank(50_000, id="cash"),
            {"kind": "brokerage", "id": "fund", "balance": 20_000, "growth_pct": 5},
            {"kind": "traditional_ira", "id": "ira", "balance": 80_000, "growth_pct": 5},
            {"kind": "roth_ira", "id": "roth", "balance": 10_000, "growth_pct": 5},
        ]
        john = person("John", "1958-03", accounts, jobs=[job(120_000)], retire=70) | {
            "contribution_plans": [{"account": "roth", "amount_annual": 2_400}],
            "savings_policy": {"cash_floor": 20_000, "sweep_to": "fund"},
            "roth_conversion": {"amount_annual": 5_000, "source": "ira", "target": "roth"},
        }
        jane = person("Jane", "1960-05", spend=20_000)
        spec = household(john, jane, married=True, end=2028, events=[event("die", "john", 2026, 9)])
        saved = self.assert_goes_on(spec, 8, 9, 11)
        late = saved[9].relationships.final_returns[0].person
        self.assertEqual((late.contribution_plans, late.savings_policy, late.roth_conversion), (None, None, None))

    def test_a_health_savings_account_that_a_survivor_takes_over(self):
        """What John put in until his death is his deduction, not Jane's, who has the account since."""
        hsa = {"kind": "hsa", "id": "hsa", "balance": 5_000, "growth_pct": 4, "coverage": "family"}
        plan = {"account": "hsa", "amount_annual": 1_800, "source": "bank"}
        john = person("John", "1980-03", [bank(50_000), hsa], jobs=[job(120_000)], contribution_plans=[plan])
        jane = person("Jane", "1981-05", jobs=[job(150_000, id="other", company="Bargain Ben")])
        spec = household(john, jane, married=True, end=2027, events=[event("die", "john", 2026, 7)])
        saved = self.assert_goes_on(spec, 7, 10)
        (taken_over,) = (one for one in saved[7].people[0].accounts if one.kind == "hsa")
        self.assertIsNone(taken_over.year_to_date)

    def test_iras_that_a_survivor_takes_over(self):
        """What the two put in their IRAs is over the limit of one: no warning, since a part of it was John's."""
        people = [
            person(name, birth, [bank(50_000), {"kind": "traditional_ira", "id": f"ira_{k}", "balance": 50_000}])
            | {"jobs": [job(150_000, id=f"job_{k}", company=company)]}
            | {"contribution_plans": [{"account": f"ira_{k}", "amount_annual": 6_000}]}
            for k, (name, birth, company) in enumerate(
                (("John", "1980-03", "Example Analytics"), ("Jane", "1981-05", "Bargain Ben"))
            )
        ]
        spec = household(*people, married=True, end=2027, events=[event("die", "john", 2026, 10)])
        saved = self.assert_goes_on(spec, 11)
        self.assertNotIn("contributed_over_limit", [found.code for found in validate_spec(saved[11])])

    def test_two_deaths_in_one_year(self):
        john = person("John", "1950-03", [bank(50_000)], jobs=[job(90_000)], retire=80)
        jane = person("Jane", "1951-05", jobs=[job(60_000, id="other", company="Bargain Ben")], retire=80)
        morgan = person("Morgan", "1981-05")
        events = [event("die", "john", 2026, 3), event("die", "jane", 2026, 8)]
        saved = self.assert_goes_on(household(john, jane, morgan, married=True, end=2028, events=events), 5, 9, 11)
        found = [(one.person.id, one.spouse) for one in saved[9].relationships.final_returns]
        self.assertEqual(found, [("jane", None), ("john", "jane")])

    def test_a_death_of_another_year_is_refused(self):
        jane = person("Jane", "1960-05") | {"year_to_date": {}, "age": 66}
        john = person("John", "1958-03") | {"accounts": []}
        spec = household(jane, end=2028)
        spec["meta"]["start"] = "2026-07"
        for died, refused in (("2026-05", False), ("2026-07", True), ("2025-12", True)):
            with self.subTest(died=died):
                final = {"died": died, "settled_by": "jane", "person": john}
                spec["relationships"] = {"final_returns": [final]}
                found = {one.code for one in validate_spec(HouseholdSpec.model_validate(spec))}
                self.assertEqual("final_return_not_of_the_year" in found, refused)


if __name__ == "__main__":
    unittest.main()
