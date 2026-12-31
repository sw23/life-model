# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Virginia's age deduction on separate returns goes by the income of both spouses (Va. Code §58.1-322.03(5)(b)), so both
raise the cash for the year's tax before either return is figured."""

import unittest

from ..spec import HouseholdSpec, build_household


class TestTheIncomeOfBothSpouses(unittest.TestCase):
    def test_each_return_counts_the_others_december_withdrawal(self):
        people = [
            {
                "id": name.lower(),
                "name": name,
                "age": 72,
                "birth": "1954-01",
                "retirement_age": 66,
                "spending": {"amount_annual": pension, "growth_pct": "economy"},
                "accounts": [
                    {"kind": "bank", "company": "Bank", "balance": 1_000, "interest_pct": 0},
                    {"kind": "traditional_ira", "balance": 400_000, "growth_pct": 0},
                    {
                        "kind": "pension",
                        "company": "Plan",
                        "vesting_years": 0,
                        "benefit_annual": pension,
                        "payout_start": "2020-01",
                    },
                ],
            }
            for name, pension in (("Kim", 34_000), ("Lee", 44_000))
        ]
        for order in (["kim", "lee"], ["lee", "kim"]):
            with self.subTest(order=order):
                spec = {
                    "spec_version": 2,
                    "meta": {"name": "virginia", "start_year": 2026, "end_year": 2026, "default_state": "VA"},
                    "people": people,
                    "relationships": {"marriages": [{"spouses": order}]},
                    "tax_elections": [{"person": "kim", "election": "married_filing_separately"}],
                }
                household = build_household(HouseholdSpec.model_validate(spec))
                household.model.checks = "strict"
                household.model.run()
                returns = list(household.model.tax_returns.values())
                left = 24_000 - (sum(filed.agi for filed in returns) - 75_000)
                self.assertTrue(0 < left < 24_000)
                for filed in returns:
                    self.assertAlmostEqual(filed.state_return.subtractions, left / 2, places=2)


if __name__ == "__main__":
    unittest.main()
