# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved household keeps what its earlier returns leave for later ones: the balance still to be settled, losses and gifts
carried forward, and the income that later rules look back at (``tax_balances`` and ``tax_history``)."""

import unittest

from .saved_household_helpers import SavedHouseholdCase, bank, event, household, job, person

W4 = {"withholding": "w4_default"}


class TestTheTaxHistory(SavedHouseholdCase):
    def test_a_tax_balance_is_settled_in_april(self):
        john = person("John", "1984-06", jobs=[job(120_000, bonus_pct=30, payroll=W4)])
        saved = self.assert_goes_on(household(john, end=2029, state="CA"), 12, 14, 24)
        ((balance,), (filed,)) = saved[12].people[0].tax_balances, saved[12].people[0].tax_history.returns
        self.assertEqual((balance.country, filed.year), ("US", 2026))
        self.assertGreater(balance.due + balance.refund, 0)

    def test_losses_and_gifts_carried_forward(self):
        fund = {
            "kind": "brokerage",
            "company": "Example Brokerage",
            "growth_pct": 2,
            "lots": [{"value": 100_000, "cost_basis": 180_000, "acquired_year": 2015}],
        }
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 400_000, "growth_pct": 4}
        gift = {"kind": "donation", "charity": "Community Food Bank", "amount_annual": 60_000, "end_year": 2027}
        john = person("John", "1960-06", [bank(300_000), fund, ira], spend=20_000, giving=[gift])
        john |= {"roth_conversion": {"amount_annual": 60_000}}
        john["accounts"].append({"kind": "roth_ira", "id": "roth", "balance": 0})
        roof = event("one_time_expense", "john", 2026, 5, amount=350_000, name="Roof")
        saved = self.assert_goes_on(household(john, end=2031, events=[roof]), 12, 24)
        history = saved[12].people[0].tax_history
        self.assertGreater(history.capital_loss, 10_000)
        self.assertEqual([gift.year for gift in history.charitable_gifts], [2026])
        self.assertEqual([(filed.year, filed.filing_status) for filed in history.returns], [(2026, "single")])

    def test_estimated_tax_goes_by_last_years_return(self):
        business = {"kind": "self_employed", "id": "job", "business": "Example Analytics", "net_profit_annual": 90_000}
        john = person("John", "1970-06", [bank(80_000)], jobs=[business])
        paid = {"person": "john", "policy": "safe_harbor", "prior_year_tax": 24_000, "prior_year_agi": 110_000}
        saved = self.assert_goes_on(household(john, end=2029, estimated_payments=[paid]), 12, 24)
        self.assertGreater(saved[12].people[0].tax_history.january_estimate, 0)

    def test_the_penalty_of_a_year_goes_by_last_years_tax(self):
        """Withholding covers last year's tax or it does not (Form 2210 line 8), also for somebody who pays no estimates."""
        john = person("John", "1984-06", jobs=[job(120_000, bonus_pct=40, payroll=W4)])
        spec = household(john, end=2029, state="CA")
        saved = self.assert_goes_on(spec, 12, 18, 24)
        model, _ = self.saves(spec)
        filed = {one.year: one for one in model.tax_returns.values()}
        self.assertAlmostEqual(saved[12].people[0].tax_history.returns[-1].tax, filed[2026].tax_for_estimates, places=2)


if __name__ == "__main__":
    unittest.main()
