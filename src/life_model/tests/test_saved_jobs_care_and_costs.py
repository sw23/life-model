# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved household goes on with the clocks and claims under way (an employer's vesting, a stock purchase plan's offering, a
disability, long-term care) and with the price level of the model's own cost tables."""

import unittest

from ..economy import EconomyModel
from ..model import LifeModel
from ..spec import HouseholdSpec, build_model
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person


class TestALifePolicy(SavedHouseholdCase):
    def test_one_that_is_over_is_not_written(self):
        """A 20-year term from 2009 ends in 2029, and a policy nobody could pay for has lapsed."""
        ending = {"kind": "life", "id": "ending", "policy": "term", "death_benefit": 500_000, "premium_monthly": 90}
        ending |= {"term_years": 20, "issue_year": 2009, "issue_month": 3}
        john = person("John", "1970-06", jobs=[job(90_000)], insurance=[ending])
        saved = self.assert_goes_on(household(john, end=2032), 24, 48, 60)
        self.assertEqual([len(saved[k].people[0].insurance) for k in (24, 60)], [1, 0])


class TestAJob(SavedHouseholdCase):
    def test_the_vesting_of_an_employers_match(self):
        plan = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 50_000, "pretax_contrib_pct": 6}
        plan |= {"match_tiers": [{"match_pct": 100, "up_to_pay_pct": 6}], "match_vesting_years": 4, "growth_pct": 5}
        for ends, vested in (("2028-09", False), ("2029-02", True)):
            with self.subTest(job_ends=ends):
                john = person("John", "1984-06", [bank(), plan], jobs=[job(100_000, end_year=ends)])
                saved = self.assert_goes_on(household(john, end=2030), 6, 12, 30)
                self.assertEqual([saved[k].people[0].jobs[0].years_of_service for k in (6, 12, 30)], [1, 1, 3])
                self.assertAlmostEqual(saved[12].people[0].accounts[-1].unvested_match, 6_137.12, delta=100)
                model, _ = self.saves(household(john, end=2030))
                forfeited = [e for e in model.ledger.entries if str(e.kind) == "forfeit"]
                self.assertEqual(not forfeited, vested)

    def test_the_wages_of_last_year_decide_on_roth_catch_up(self):
        """The employer paid John over 150,000 the year before, so his catch-up contributions of the year are Roth (IRC
        §414(v)(7)(A)), whichever month the household is saved in."""
        plan = {"kind": "401k", "id": "plan", "job": "job", "pretax_balance": 90_000, "pretax_contrib_pct": 20}
        john = person("John", "1971-06", [bank(), plan | {"growth_pct": 5}], jobs=[job(180_000)])
        saved = self.assert_goes_on(household(john, end=2029, state="CA"), 6, 12, 18, 24)
        self.assertAlmostEqual(saved[12].people[0].jobs[0].last_year_payroll_wages, 180_000)
        self.assertIsNone(saved[6].people[0].jobs[0].last_year_payroll_wages)

    def test_a_job_that_began_in_the_year(self):
        """Its pay so far is that of its own months, and the earlier job's wages stay in the person's income."""
        change = event(
            "change_job", "john", 2026, 5, job="job", stop=True, new_job=job(130_000, id="next", company="Bargain Ben")
        )
        john = person("John", "1984-06", jobs=[job(100_000, payroll={"withholding": "w4_default"})])
        saved = self.assert_goes_on(household(john, end=2028, state="CA", events=[change]), 4, 6, 11, 14)
        (now,), earlier = saved[11].people[0].jobs, saved[11].people[0].year_to_date
        self.assertEqual((now.id, now.start_year, set(now.year_to_date.figures())), ("next", "2026-05", {"gross_pay"}))
        self.assertEqual(
            {(one.item, one.month) for one in earlier.income if one.type == "wages"},
            {(None, month) for month in range(1, 6)},
        )
        self.assertEqual([one.employer for one in earlier.us.withheld], ["Example Analytics"])
        self.assertIsNone(saved[14].people[0].jobs[0].start_year)

    def test_unvested_stock_of_a_run_that_began_in_june(self):
        """The year's figure is that of its first month, in which the grant is worth what it was made for."""
        john = person("John", "1980-06", jobs=[job(90_000, stock_plan={"signon_value": 40_000, "growth_pct": 6})])
        spec = household(john, end=2028)
        spec["meta"]["start"] = "2026-06"
        spec["people"][0]["age"] = 46
        saved = self.assert_goes_on(spec, 3, 9)
        frame = build_model(saved[3]).run().model_frame.set_index("Year")
        self.assertAlmostEqual(frame.at[2026, "Stock Unvested"], 40_000)

    def test_the_offering_of_a_stock_purchase_plan(self):
        """10% of 10,000 a month set aside for the September purchase, at 85% of the lower of March's price and
        September's."""
        espp = {"contribution_pct": 10, "discount_pct": 15, "purchase_months": [3, 9], "lookback": True}
        john = person("John", "1984-06", [bank(50_000)], jobs=[job(120_000, espp=espp)])
        saved = self.assert_goes_on(household(john, end=2028), 1, 5, 6, 11, 13)
        offering = saved[5].people[0].jobs[0].espp
        self.assertAlmostEqual(offering.set_aside, 2_000)
        self.assertAlmostEqual(offering.offering_price_pct, 100 / 1.07 ** (3 / 12))
        self.assertAlmostEqual(offering.bought_this_year, 3_000 / 0.85, places=2)


class TestInsuranceAndCare(SavedHouseholdCase):
    def test_a_disability_benefit_in_payment(self):
        policies = [
            {"kind": "disability", "premium_annual": 1_200, "benefit_pct": 60, "elimination_months": 3},
            {"kind": "disability", "premium_annual": 600, "benefit_pct": 10, "benefit_end_age": 51},
        ]
        policies = [{**one, "coverage_amount": 60_000} for one in policies]
        policies[1]["premiums_pretax"] = True
        john = person("John", "1978-06", jobs=[job(90_000)], insurance=policies)
        spec = household(john, end=2031, events=[event("disability", "john", 2027, 3)])
        saved = self.assert_goes_on(spec, 14, 15, 18, 36)
        claims = {one.benefit_pct: one.claim for one in saved[15].people[0].insurance}
        self.assertEqual((claims[60].paid_from, round(claims[60].benefit_monthly)), ("2027-06", 4_590))
        self.assertIsNone(saved[14].people[0].insurance[0].claim)

    def test_a_policys_premium_and_an_inflation_rider(self):
        policy = {"kind": "umbrella", "premium_annual": 400, "coverage_amount": 1_000_000, "premium_increase_pct": 5}
        saved = self.assert_goes_on(household(person("John", "1984-06", insurance=[policy]), end=2031), 12, 24)
        self.assertEqual(saved[24].people[0].insurance[0].began_in, 2026)

    def care(self, **fields) -> dict:
        policy = {"kind": "ltc", "premium_annual": 3_000, "coverage_amount": 40_000, "elimination_months": 6}
        policy |= {"lifetime_benefit_max": 90_000, "benefit_growth_pct": 3}
        need = {"long_term_care": True, "medical_costs": True, "medicare": True}
        need["care"] = {"setting": "assisted_living", "months_left": 40, "months_so_far": 2}
        return person("John", "1940-06", [bank(900_000)], healthcare={**need, **fields}, insurance=[policy])

    def test_a_long_term_care_episode(self):
        saved = self.assert_goes_on(household(self.care(), end=2029), 3, 6, 12, 18, 30)
        care = saved[6].people[0].healthcare.care
        self.assertEqual((care.setting, care.months_left, care.months_so_far), ("assisted_living", 34, 8))
        self.assertEqual(sorted(saved[6].people[0].healthcare.year_to_date.care_months), [3, 4, 5, 6, 7, 8])
        self.assertGreater(saved[30].people[0].insurance[0].lifetime_benefit_paid, 40_000)

    def test_care_that_medicaid_pays(self):
        john = self.care(medicaid=True)
        john |= {"accounts": [bank(30_000)], "insurance": []}
        john["public_pensions"] = [{"program": "social_security", "claim_age": 67, "pia_override_monthly": 1_600}]
        saved = self.assert_goes_on(household(john, end=2029), 6, 12, 18)
        self.assertGreater(saved[12].people[0].healthcare.care.program_records["Medicaid"]["income"], 1_600)
        self.assertGreater(saved[18].people[0].healthcare.year_to_date.care_paid_by_program, 0)


class TestTheCostTables(SavedHouseholdCase):
    def test_the_costs_of_the_models_own_tables(self):
        """A young child's care, school and college, a retiree's medical costs, Medicare, and a funeral."""
        john = person("John", "1990-06", jobs=[job(120_000)], children=[{"name": "Kit", "birth_year": 2024}])
        pat = person("Pat", "1945-06", healthcare={"medical_costs": True, "medicare": True})
        spec = household(john, pat, end=2046, events=[event("die", "pat", 2031, 5)], economy={"inflation_pct": 4})
        saved = self.assert_goes_on(spec, 12, 30, 48, 66)
        self.assertEqual([saved[k].economy.cost_tables_year for k in (12, 48)], [2026, 2026])
        self.assertIsNone(saved[48].people[0].children[0].cost_override_annual)

    def test_a_household_that_gives_the_year(self):
        """Tables of 2026 in a run from 2028: two years at the 4% given and at the long-run 3%."""
        john = person("John", "1984-06", children=[{"name": "Kit", "birth_year": 2025}]) | {"age": 43}
        spec = household(john, end=2029)
        spec["meta"]["start_year"] = 2028
        cost = {}
        for name, economy in (
            ("plain", {}),
            ("tables", {"cost_tables_year": 2026, "earlier_years": {"inflation_pct": {2027: 4}}}),
        ):
            spec["economy"] = economy
            model = build_model(HouseholdSpec.model_validate(spec))
            cost[name] = model.household.people["john"].children[0].yearly_cost()
        self.assertAlmostEqual(cost["tables"] / cost["plain"], 1.03 * 1.04)

    def test_without_it_the_tables_are_in_the_start_years_money(self):
        economy = LifeModel(start_year=2027, end_year=2030).economy
        self.assertIsInstance(economy, EconomyModel)
        self.assertEqual(economy.table_price_level(2030), economy.cumulative_inflation(2030))


if __name__ == "__main__":
    unittest.main()
