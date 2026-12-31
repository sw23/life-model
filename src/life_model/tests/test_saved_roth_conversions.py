# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved household keeps the years of its Roth conversions: the taxable part of one that comes out within five years,
before 59.5, carries the 10% additional tax (IRC §408A(d)(3)(F))."""

import unittest

from ..spec import HouseholdSpec, build_model
from ..spec.validate import validate_spec
from .saved_household_helpers import SavedHouseholdCase, bank, event, household, person


def roth(**fields) -> dict:
    return {"kind": "roth_ira", "id": "roth", "balance": 50_000, "contribution_basis": 0, "growth_pct": 0, **fields}


class TestTheFiveYears(SavedHouseholdCase):
    def test_conversions_of_the_run(self):
        accounts = [
            bank(150_000),
            {
                "kind": "traditional_ira",
                "id": "ira",
                "balance": 400_000,
                "nondeductible_basis": 40_000,
                "growth_pct": 5,
            },
            roth(balance=20_000, contribution_basis=15_000),
        ]
        policy = {"amount_annual": 60_000, "source": "ira", "target": "roth"}
        john = person("John", "1975-06", accounts, spend=40_000, retire=50, roth_conversion=policy)
        stop = event("one_time_expense", "john", 2029, 3, name="Roof", amount=120_000)
        saved = self.assert_goes_on(household(john, end=2034, events=[stop]), 24, 36, 72)
        (account,) = (a for a in saved[36].people[0].accounts if a.kind == "roth_ira")
        self.assertEqual([lot.year for lot in account.recent_conversions], [2026, 2027, 2028])
        self.assertLess(account.recent_conversions[0].taxable, account.recent_conversions[0].amount)

    def additional_tax(self, **fields) -> float:
        """What taking 40,000 out of the Roth IRA in 2026 adds in tax for John, who is 50."""
        spec = household(person("John", "1975-06", [bank(), roth(conversion_basis=50_000, **fields)]))
        model = build_model(HouseholdSpec.model_validate(spec))
        model.household.items["roth"].withdraw(40_000)
        return model.household.people["john"].income.penalties

    def test_conversions_from_before_the_run(self):
        self.assertEqual(self.additional_tax(), 0)
        self.assertEqual(self.additional_tax(recent_conversions=[{"year": 2021, "amount": 50_000}]), 0)
        self.assertAlmostEqual(self.additional_tax(recent_conversions=[{"year": 2022, "amount": 50_000}]), 4_000)
        # The oldest come out first: 30,000, then half of the 20,000 of 2024, of which 5,000 was taxed.
        recent = [{"year": 2024, "amount": 20_000, "taxable": 10_000}]
        self.assertAlmostEqual(self.additional_tax(recent_conversions=recent), 500)

    def test_more_than_was_converted(self):
        account = roth(conversion_basis=10_000, recent_conversions=[{"year": 2024, "amount": 20_000}])
        spec = HouseholdSpec.model_validate(household(person("John", "1975-06", [bank(), account])))
        self.assertIn("recent_conversions_over_basis", {finding.code for finding in validate_spec(spec)})


if __name__ == "__main__":
    unittest.main()
