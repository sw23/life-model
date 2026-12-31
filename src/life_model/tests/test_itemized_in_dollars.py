# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. return's medical and charity inputs are converted into dollars.

Each agent notes the currency it booked an amount in: a medical cost in the health system's (an entered cost in the
spending's), a cash gift or donor-advised fund contribution in the donor's, shares given in their account's, a
long-term care premium in its policy's. The U.S. return converts each at the year's average rate, as it does a
foreign home's property tax and mortgage interest. ZZD converts at 4 a dollar.
"""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..charity.daf import DonorAdvisedFund
from ..charity.donation import Donation, DonationType
from ..countries.us.person_rules import charitable_deductions, unreimbursed_medical_expenses
from ..countries.us.profile import us_profile
from ..countries.us.tax.deductions import (
    charitable_deduction,
    deductible_insurance_premiums,
    settle_property_carryforwards,
)
from ..countries.us.tax.federal import FilingStatus
from ..healthcare.long_term_care import LongTermCare
from ..healthcare.medical_costs import MedicalCosts
from ..insurance.general_insurance import Insurance, InsuranceType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config


def _abe() -> Person:
    """A U.S. citizen living in ZZ, banking in ZZD."""
    model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
    abe = Person(Family(model), "Abe", 50, 100, Spending(model, base_annual=0), country="ZZ", citizenships=["US", "ZZ"])
    BankAccount(abe, company="Bank", balance=1_000_000, interest_pct=0, currency="ZZD")
    return abe


class TestMedicalCostsInDollars(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.abe = _abe()

    def test_a_zzd_medical_cost_is_deducted_in_dollars(self):
        costs = MedicalCosts(self.abe, annual_cost=40_000)
        for _ in range(12):
            costs.pre_step()
        self.assertAlmostEqual(costs.stat_medical_costs, 10_000, places=6)  # (the model reports in dollars)
        self.assertAlmostEqual(costs.costs_by_currency["ZZD"], 40_000, places=6)
        self.assertAlmostEqual(unreimbursed_medical_expenses(self.abe), 10_000, places=6)

    def test_a_cost_charged_in_two_currencies_converts_each_part(self):
        """Half the year in dollars, half in ZZD (the spending's currency changes, as at a move)."""
        costs = MedicalCosts(self.abe, annual_cost=40_000)
        self.abe.spending.currency = "USD"
        for _ in range(6):
            costs.pre_step()
        self.abe.spending.currency = "ZZD"
        for _ in range(6):
            costs.pre_step()
        self.assertEqual(costs.costs_by_currency, {"USD": 20_000, "ZZD": 20_000})
        self.assertAlmostEqual(unreimbursed_medical_expenses(self.abe), 25_000, places=6)

    def test_a_new_year_starts_a_new_tally(self):
        costs = MedicalCosts(self.abe, annual_cost=12_000)
        costs.pre_step()
        costs.on_year_start()
        self.assertEqual(costs.costs_by_currency, {})

    def test_zzd_long_term_care_is_deducted_in_dollars(self):
        """ZZ's long-term care costs are in ZZD (the spending's currency); a policy's payout comes off them."""
        care = LongTermCare(self.abe)
        care.in_care, care.care_months_remaining = True, 12
        for _ in range(3):
            care._charge_care_month()
        charged = care.costs_by_currency["ZZD"]
        self.assertGreater(charged, 0)
        self.assertAlmostEqual(care.stat_medical_costs, charged / 4, places=6)  # (the model reports in dollars)
        self.assertEqual(care.costs_by_currency, {"ZZD": charged})
        self.assertAlmostEqual(unreimbursed_medical_expenses(self.abe), charged / 4, places=6)
        care._book(-charged / 2)
        self.assertEqual(care.costs_by_currency, {"ZZD": charged / 2})

    def test_a_zzd_long_term_care_premium_is_capped_in_dollars(self):
        """3,000 ZZD is $750, under the 2026 §213(d)(10) limit at 50 ($930; the ZZD figure is over it)."""
        policy = Insurance(self.abe, InsuranceType.LONG_TERM_CARE, "Co", 3_000, 100_000, currency="ZZD")
        policy.premium_paid_year = (2026, 3_000)
        self.assertAlmostEqual(deductible_insurance_premiums(self.abe), 750, places=6)


class TestCharityInDollars(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.abe = _abe()

    def test_a_zzd_cash_gift_is_deducted_in_dollars(self):
        gift = Donation(self.abe, "Charity", 40_000)
        gift.make_donation()
        self.assertEqual((gift.cash_given_this_year, gift.cash_currency), (40_000, "ZZD"))
        self.assertAlmostEqual(charitable_deductions(self.abe), 10_000, places=6)

    def test_a_zzd_daf_contribution_is_deducted_in_dollars(self):
        fund = DonorAdvisedFund(self.abe, "Fund", currency="ZZD")
        fund.contribute(8_000)
        self.assertEqual(fund.contributions_by_currency, {"ZZD": 8_000})
        self.assertAlmostEqual(charitable_deductions(self.abe), 2_000, places=6)

    def test_what_is_left_of_a_gift_of_zzd_shares_is_carried_in_dollars(self):
        """400,000 ZZD of shares are $100,000, and they cost as much, so all of it is the gift (a U.S. person's foreign fund is
        deducted at its basis when that is less, §170(e)(1)(A)). With $100,000 of income, $30,000 (30%) is deducted in 2026,
        less the floor of $500, and $70,000 is carried, with the floor (IRC §170(b)(1)(C), (d)(1)(C))."""
        shares = Lot(400_000, 400_000, 2015)
        BrokerageAccount(self.abe, company="Broker", lots=[shares], growth_pct=0, dividend_yield_pct=0, currency="ZZD")
        gift = Donation(self.abe, "Charity", 400_000, donation_type=DonationType.STOCK)
        gift.make_donation()
        self.assertEqual(gift.property_by_currency, {"ZZD": 400_000})
        config = self.abe.model.config_for_year(2026)
        found = charitable_deduction([self.abe], 100_000, FilingStatus.SINGLE, config)
        self.assertAlmostEqual(found.property_allowed, 30_000)
        settle_property_carryforwards([self.abe], found.property_allowed, 2026, config, floor_disallowed=500)
        ((year, carried),) = us_profile(self.abe).charitable_property_carryforwards
        self.assertEqual((year, round(carried, 2)), (2026, 70_500))


class TestOneCurrency(unittest.TestCase):
    def test_dollar_amounts_are_unchanged(self):
        model = LifeModel(start_year=2026, end_year=2027)
        lee = Person(Family(model), "Lee", 50, 100, Spending(model, base_annual=0))
        BankAccount(lee, company="Bank", balance=1_000_000, interest_pct=0)
        costs = MedicalCosts(lee, annual_cost=10_000)
        for _ in range(12):
            costs.pre_step()
        Donation(lee, "Charity", 3_000).make_donation()
        self.assertEqual(unreimbursed_medical_expenses(lee), costs.stat_medical_costs)
        self.assertEqual(charitable_deductions(lee), 3_000)


if __name__ == "__main__":
    unittest.main()
