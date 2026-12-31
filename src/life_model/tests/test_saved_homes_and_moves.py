# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved household keeps which home is the main one and since when, what was paid on a home sold earlier in the year, where the
person lived earlier in it, and what education credits and returned contributions go by."""

import unittest

from ..spec import build_model
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person

HOUSE = {
    "kind": "home",
    "id": "house",
    "name": "House",
    "purchase_price": 300_000,
    "purchase_year": 2015,
    "current_value": 500_000,
    "mortgage": {"original_amount": 250_000, "rate_pct": 4, "term_years": 30, "origination": "2015-03"},
    "expenses": {"property_tax_pct": 2},
}
CABIN = {
    "kind": "home",
    "id": "cabin",
    "name": "Cabin",
    "purchase_price": 200_000,
    "purchase_year": 2018,
    "current_value": 420_000,
    "expenses": {"property_tax_pct": 1.5},
}


class TestHomes(SavedHouseholdCase):
    def owner(self, *homes: dict, **fields) -> dict:
        return person("John", "1970-06", [bank(500_000)], jobs=[job(140_000)], housing=list(homes), **fields)

    def test_a_home_sold_earlier_in_the_year(self):
        """Its interest and property tax to the sale are itemized, with those of a line of credit the sale repaid."""
        line = {"kind": "heloc", "home": "house", "credit_limit": 50_000, "balance": 20_000, "rate_pct": 8}
        line |= {"improvement_balance": 20_000}
        spec = household(self.owner(HOUSE, debts=[line]), end=2028, state="CA")
        spec["events"] = [event("sell_home", "john", 2026, 9, home="house")]
        saved = self.assert_goes_on(spec, 8, 9, 11, 12)
        (sold,) = saved[9].people[0].year_to_date.homes_sold
        self.assertEqual((sold.month, sold.id, len(sold.lines), sold.main), (9, "house", 1, None))
        self.assertEqual((sold.mortgage.taken_out, sorted(sold.mortgage.balances)), ("2015-03", list(range(1, 9))))
        self.assertAlmostEqual(sold.property_tax_paid, 500_000 * 0.02 * 8 / 12, places=2)
        self.assertEqual(saved[9].people[0].housing, [])

    def test_a_home_sold_in_january(self):
        """Before a payment of the year."""
        spec = household(
            self.owner(HOUSE), end=2027, state="CA", events=[event("sell_home", "john", 2026, 1, home="house")]
        )
        self.assert_goes_on(spec, 1, 6)

    def test_a_second_home_that_became_the_main_one(self):
        """Sold in 2031, four years after it became the main home: the years before that are not excluded (IRC §121(b)(5))."""
        events = [
            event("sell_home", "john", 2027, 5, home="house"),
            event("sell_home", "john", 2031, 8, home="cabin"),
        ]
        spec = household(self.owner(HOUSE, CABIN), end=2032, state="CA", events=events)
        saved = self.assert_goes_on(spec, 16, 17, 24, 61)
        self.assertEqual([saved[k].people[0].housing[0].main_since for k in (16, 17, 61)], [None, "2027-05", "2027-05"])

    def test_a_home_bought_soon_after_the_main_one_was_sold(self):
        """It takes the cabin's place, also when the household was saved between the two."""
        new = {"kind": "home", "id": "new", "name": "New", "purchase_price": 300_000, "value_growth_pct": 12}
        new["expenses"] = {"property_tax_pct": 1}
        events = [
            event("sell_home", "john", 2027, 5, home="house"),
            event("buy_home", "john", 2027, 10, home=new),
            event("sell_home", "john", 2031, 8, home="new"),
        ]
        spec = household(self.owner({**HOUSE, "mortgage": None}, CABIN), end=2031, state="CA", events=events)
        saved = self.assert_goes_on(spec, 17, 20, 24)
        self.assertEqual(saved[20].people[0].main_home_sold_in, "2027-05")

    def test_insurance_paid_for_at_once_that_a_refinance_ended(self):
        """An FHA premium counts for the months to the refinance, and the new loan's from then on (IRC §163(h)(4)(F))."""
        loan = {"original_amount": 800_000, "rate_pct": 7, "term_years": 30, "origination": "2025-03"}
        loan["upfront_insurance"] = 14_000
        home = {**HOUSE, "purchase_price": 900_000, "purchase_year": 2025, "current_value": None, "mortgage": loan}
        terms = {"rate_pct": 5, "term_years": 30, "costs": 16_000, "upfront_insurance": 13_000}
        owner = person("John", "1980-06", [bank(200_000)], jobs=[job(80_000)], housing=[home], spend=10_000)
        events = [event("refinance", "john", 2026, 6, debt="house", **terms)]
        saved = self.assert_goes_on(household(owner, end=2028, state="CA", events=events), 5, 6, 11, 12)
        (ended,) = saved[6].people[0].housing[0].mortgage.year_to_date.ended_insurance
        self.assertEqual((ended.amount, ended.ended), (14_000, "2026-06"))

    def test_a_main_home_that_a_state_taxes(self):
        """Pennsylvania taxes the gain on a main home that the federal exclusion leaves, apart from other gains."""
        home = {**HOUSE, "purchase_price": 200_000, "current_value": 700_000, "mortgage": None}
        spec = household(
            self.owner(home), end=2027, state="PA", events=[event("sell_home", "john", 2026, 5, home="house")]
        )
        saved = self.assert_goes_on(spec, 5, 9, 11)
        self.assertEqual(saved[9].people[0].year_to_date.us.main_homes_sold, ["house"])

    def test_a_main_home_sold_with_no_gain_that_is_taxed(self):
        """The home keeps its id when the household is saved again: no income names it."""
        home = {**HOUSE, "mortgage": None}
        spec = household(self.owner(home), end=2027, events=[event("sell_home", "john", 2026, 2, home="house")])
        _, saved = self.saves(spec, 3)
        _, again = self.saves(saved[3].model_dump(mode="json", by_alias=True), 4)
        so_far = again[4].people[0].year_to_date
        self.assertEqual([sold.id for sold in so_far.homes_sold], ["house"])
        self.assertEqual(so_far.us.main_homes_sold, ["house"])
        build_model(again[4])


class TestAMove(SavedHouseholdCase):
    def test_two_states_in_one_year(self):
        """The part-year returns count the months of each state, the ones before the save too."""
        john = person("John", "1984-06", jobs=[job(120_000, payroll={"withholding": "w4_default"})])
        spec = household(john, end=2028, state="CA", events=[event("move", "john", 2026, 5, state="GA")])
        saved = self.assert_goes_on(spec, 3, 4, 5, 11, 12)
        self.assertEqual([(one.state, one.from_) for one in saved[5].people[0].residency], [("GA", "2026-05")])
        self.assertEqual([(one.state, one.from_) for one in saved[12].people[0].residency], [("GA", None)])


class TestCreditsAndContributions(SavedHouseholdCase):
    def test_the_years_of_the_american_opportunity_credit(self):
        kit = {"id": "kit", "name": "Kit", "birth_year": 2007, "birth_month": 9, "college_cost_annual": 18_000}
        plan = {"kind": "529", "id": "plan", "beneficiary": "kit", "balance": 60_000, "growth_pct": 5}
        john = person("John", "1975-06", [bank(80_000), plan], jobs=[job(75_000)], children=[kit])
        saved = self.assert_goes_on(household(john, end=2031), 5, 12, 30)
        self.assertEqual(saved[30].people[0].tax_history.american_opportunity_years, {"Kit": 2})
        self.assertEqual(saved[5].people[0].year_to_date.us.education_kept_for_credit, {"Kit": 4_000})

    def test_a_roth_contribution_over_the_limit_is_returned_with_its_earnings(self):
        accounts = [bank(150_000), {"kind": "roth_ira", "id": "roth", "balance": 1_000, "growth_pct": 12}]
        plans = [{"account": "roth", "max_out": True}]
        john = person("John", "1984-06", accounts, jobs=[job(160_500)], contribution_plans=plans)
        saved = self.assert_goes_on(household(john, end=2028), 1, 6, 11, 18)
        block = saved[6].people[0].accounts[-1].year_to_date
        self.assertAlmostEqual(block.contributed, 3_750)  # an equal part in each month
        self.assertEqual(sorted(block.by_month.earned), [1, 2, 3, 4, 5, 6])


if __name__ == "__main__":
    unittest.main()
