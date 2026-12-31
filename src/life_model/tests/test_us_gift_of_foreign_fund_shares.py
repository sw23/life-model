# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a U.S. return deducts for shares given to a charity.

IRC §170(e)(1)(A): the contribution "shall be reduced by ... the amount of gain which would not have been long-term capital gain ... if the
property contributed had been sold by the taxpayer at its fair market value". A sale of a foreign fund under mark-to-market gives
ordinary income (§1296(c)(1)(A)), so its shares count at their adjusted basis, if less than the value; 26 CFR §1.170A-4(c)(1)(ii) gives what
is given of a lot its part of the basis. From 2026 an itemizer's gifts are reduced by 0.5% of AGI (§170(b)(1)(I)).

The fund is worth CAD 800,000 and cost CAD 100,000; CAD 100,000 of it is given in January. A U.S. dollar is 1.40 Canadian ones in 2026 and
1.25 in 2027."""

import unittest

import yaml

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..api import build
from ..charity.donation import Donation, DonationType
from .stub_countries import register_stub_countries
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import CANADIAN, us_returns
from .test_us_cross_border import _model, _person
from .test_us_foreign_fund_lots import moving


class TestAGiftOfShares(unittest.TestCase):
    def given(self, account: dict, year: int, **more) -> tuple:
        """What Pat's return has for property given to a charity after the limits, and its AGI."""
        spec = moving(account, died=(2028, 12), **more)
        gift = {"kind": "donation", "id": "gift", "charity": "Community Fund", "amount_annual": 100000}
        spec["people"][0]["giving"] = [{**gift, "donation_type": "stock", "start_year": year, "end_year": year}]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        one = us_returns(model, model.run())["pat", year]
        return one.itemized_components.get("charity_noncash", 0.0), one.agi

    def assertDeducted(self, found: tuple, amount: float) -> None:
        deducted, agi = found
        self.assertAlmostEqual(deducted, amount - 0.005 * agi, places=2)

    def test_the_first_year(self):
        """The cost of an eighth: 100,000 / 8 / 1.40 = 8,928.57, less 0.5% of an AGI of 437,500."""
        found = self.given(fund(800000, 100000), 2026, heir="heir")
        self.assertAlmostEqual(found[1], 437500, places=2)
        self.assertAlmostEqual(found[0], 6741.07, places=2)

    def test_a_basis_with_what_was_included(self):
        """An eighth of the 571,428.57 of December 2026, 71,428.57, of a value of $80,000. The limit is 30%
        of an AGI of 60,000."""
        deducted, agi = self.given(fund(800000, 100000), 2027, heir="heir")
        self.assertAlmostEqual(agi, 60000, places=2)
        self.assertAlmostEqual(deducted, 18000 - 300, places=2)

    def test_a_lot_below_its_cost(self):
        """The value, $71,428.57: a sale has no gain. Another lot gives the income to deduct it from: 420,000 / 1.40."""
        lots = [
            {"value": 800000, "cost_basis": 980000, "acquired_year": 2010},
            {"value": 500000, "cost_basis": 80000, "acquired_year": 2025, "acquired_month": 12},
        ]
        self.assertDeducted(self.given(fund(0, 0, lots=lots), 2026, heir="heir"), 71428.57)

    def test_a_joint_fund(self):
        """Pat's return has the half of the gift that was theirs; the other was a gift of Robin's, a non-resident alien."""
        found = self.given(fund(800000, 100000, joint=True), 2026, other=CANADIAN)
        self.assertDeducted(found, 8928.57 / 2)

    def test_two_citizens(self):
        self.assertDeducted(self.given(fund(800000, 100000, joint=True), 2026), 8928.57)

    def test_shares_in_the_us(self):
        """Their whole value (§170(a)), 50,000, as a sale of them has long-term capital gain; a fund abroad beside them gives an AGI of
        400,000, so the 30% limit is above it, and is held too short to be given. The same shares abroad: their cost of 10,000."""
        register_stub_countries(self)
        for country, amount in (("US", 50000), ("ZY", 10000)):
            with self.subTest(country=country):
                model = _model()
                sam = _person(model, "Sam", citizenships=["US", "ZY"])
                BankAccount(sam, balance=900_000, interest_pct=0.0)
                still = {"growth_pct": 0.0, "dividend_yield_pct": 0.0, "currency": "USD"}
                BrokerageAccount(sam, lots=[Lot(50_000, 10_000, "2010-01")], jurisdiction=country, **still)
                BrokerageAccount(sam, lots=[Lot(400_000, 0, "2025-12")], jurisdiction="ZY", **still)
                Donation(sam, "Community Fund", 50_000, DonationType.STOCK)
                model.run()
                (one,) = model.tax_returns.values()
                self.assertAlmostEqual(one.agi, 400000, places=2)
                self.assertDeducted((one.itemized_components["charity_noncash"], one.agi), amount)


if __name__ == "__main__":
    unittest.main()
