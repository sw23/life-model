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

    def test_a_retirees_returns_are_still_settled_in_april(self):
        """Somebody who had tax withheld settles in April from then on, also years after the last paycheck, and so does the
        widow(er) who takes over what they had."""
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 900_000, "growth_pct": 5}
        john = person("John", "1951-06", [bank(), ira], jobs=[job(120_000, payroll=W4)], retire=76, spend=60_000)
        jane = person("Jane", "1956-06", spend=20_000)
        spec = household(john, jane, married=True, end=2033, state="CA", events=[event("die", "john", 2030, 5)])
        saved = self.assert_goes_on(spec, 14, 24, 37, 52, 60, 66)
        history = {month: [one.tax_history.paid_during_year for one in copy.people] for month, copy in saved.items()}
        self.assertEqual((history[14], history[24]), ([None, None], ["withholding", None]))
        self.assertEqual(history[60], ["withholding"])

    def test_somebody_who_paid_estimates(self):
        business = {"kind": "self_employed", "id": "job", "business": "Example Analytics", "net_profit_annual": 90_000}
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 900_000, "growth_pct": 5}
        john = person("John", "1951-06", [bank(), ira], jobs=[business], retire=76)
        jane = person("Jane", "1956-06", spend=20_000)
        paid = {"person": "john", "quarterly": 4_000}
        events = [event("retire", "john", 2027, 6), event("die", "john", 2030, 5)]
        spec = household(john, jane, married=True, end=2033, estimated_payments=[paid], events=events)
        self.assert_goes_on(spec, 24, 37, 60)
        # Without a retirement the payments go on until the death, in a year whose joint return is settled in April.
        spec["events"] = [event("die", "john", 2028, 3)]
        self.assert_goes_on(spec, 26, 27, 30)

    def test_a_wedding_earlier_in_the_year(self):
        """What the couple's first joint return needs paid goes by the last returns of both (Pub. 505, "2025 separate returns
        and 2026 joint return"), whichever month the household is saved in."""
        john = person("John", "1980-06", jobs=[job(90_000, payroll=W4)])
        jane = person(
            "Jane", "1981-06", jobs=[job(80_000, id="other", company="Bargain Ben", payroll=W4)], spend=20_000
        )
        ira = {"kind": "traditional_ira", "id": "ira", "balance": 500_000, "growth_pct": 5}
        jane["accounts"] += [ira, {"kind": "roth_ira", "id": "roth", "balance": 0, "growth_pct": 5}]
        events = [
            event("marry", "john", 2027, 6, spouse="jane"),
            event("convert_to_roth", "jane", 2027, 10, amount=90_000),
        ]
        saved = self.assert_goes_on(household(john, jane, end=2029, state="CA", events=events), 13, 17, 18, 20, 23)
        (couple,) = saved[20].relationships.marriages
        self.assertEqual((couple.year, couple.month), (2027, 6))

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
