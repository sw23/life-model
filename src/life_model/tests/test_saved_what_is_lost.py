# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A save warns of what the household has that a spec cannot say."""

import unittest
import warnings

from ..spec import HouseholdSpec, SpecWarning, build_model, spec_from_model
from .saved_household_helpers import bank, household, job, person


class TestTheWarnings(unittest.TestCase):
    def said(self, model) -> list[str]:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            spec_from_model(model)
        return [str(one.message) for one in caught if one.category is SpecWarning]

    def after(self, spec: dict, months: int = 1):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = build_model(HouseholdSpec.model_validate(spec))
        for _ in range(months):
            model.step()
        return model

    def test_an_ordinary_household_loses_nothing(self):
        self.assertEqual(self.said(self.after(household(person("John", "1984-06", jobs=[job(90_000)])), 6)), [])

    def test_beneficiaries_set_in_python(self):
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 10_000}
        spec = household(person("John", "1960-06", [bank(), ira]), person("Jane", "1985-06"))
        model = self.after(spec)
        john, jane = (model.household.people[who] for who in ("john", "jane"))
        model.household.items["ira"].beneficiary = jane
        john.estate_beneficiary = jane
        said = self.said(model)
        self.assertEqual(len(said), 2, said)
        self.assertIn("John's estate goes to Jane", said[0])
        self.assertIn("beneficiary of John's TraditionalIRA", said[1])

    def test_the_unvested_stock_of_a_job_that_ended(self):
        stock = {"existing_grants": [{"grant_year": 2025, "value": 60_000, "vesting_schedule_pct": [25, 25, 25, 25]}]}
        john = person("John", "1984-06", jobs=[job(90_000, stock_plan=stock, end_year="2026-05")])
        self.assertEqual(self.said(self.after(household(john), 3)), [])
        self.assertIn("Stock Unvested column has for 2026", self.said(self.after(household(john), 8))[0])
        self.assertEqual(self.said(self.after(household(john), 12)), [])

    def test_a_foreign_tax_credit_carried_forward(self):
        model = self.after(household(person("John", "1960-06")))
        (john,) = model.household.people.values()
        john.profile("US").foreign_tax_carryovers["general"] = {2025: 1_000.0}
        self.assertIn("foreign tax credit", self.said(model)[0])


if __name__ == "__main__":
    unittest.main()
