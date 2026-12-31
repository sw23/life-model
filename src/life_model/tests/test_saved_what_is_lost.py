# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A save warns of what the household has that a spec cannot say."""

import unittest
import warnings

from ..spec import HouseholdSpec, SpecWarning, build_model, spec_from_model
from .saved_household_helpers import bank, event, household, job, person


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

    def test_a_foreign_tax_credit_carried_forward(self):
        model = self.after(household(person("John", "1960-06")))
        (john,) = model.household.people.values()
        john.profile("US").foreign_tax_carryovers["general"] = {2025: 1_000.0}
        self.assertIn("foreign tax credit", self.said(model)[0])

    def test_loans_that_passed_to_an_heir(self):
        loan = {"kind": "student", "original_amount": 40_000, "rate_pct": 5, "term_years": 10, "origination": "2024-01"}
        john = person("John", "1950-06", debts=[{**loan, "loan_type": "private"}])
        spec = household(john, person("Jane", "1985-06"), events=[event("die", "john", 2026, 5)])
        said = self.said(self.after(spec, 6))
        self.assertTrue(any("inherited a student loan" in one for one in said), said)
        self.assertTrue(any("what John had paid this year" in one for one in said), said)


if __name__ == "__main__":
    unittest.main()
