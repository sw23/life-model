# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A gift taken from an account in another currency than the donor's: the amount wanted is the donor's, what leaves the
account is the account's, and the ledger, the ``Charity`` column and the deduction agree. ZZD converts at 4 a dollar."""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..charity.daf import DonorAdvisedFund
from ..charity.donation import Donation, DonationType
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.deductions import _gifts
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .ontario_households import quiet_run, two_currencies, us_citizen
from .stub_countries import register_stub_countries, stub_fx_config


def _shares_household(build, **giving) -> dict:
    """An Ontario resident with US$90,000 of old shares who gives CA$10,000 of them a year (the FX path is 1.4, 1.5, 1.4)."""
    data = build()
    person = data["people"][0]
    account = person["accounts"][1]
    del account["balance"]
    account.update(currency="USD", lots=[{"acquired_year": 2015, "value": 90000, "cost_basis": 30000}])
    gift = {"kind": "donation", "charity": "Example Charity", "amount_annual": 10000, "donation_type": "stock"}
    person["giving"] = [{**gift, **giving}]
    return data


class TestSharesInDollars(unittest.TestCase):
    def test_the_ledger_and_the_column_have_the_amount_wanted(self):
        for build in (two_currencies, us_citizen):
            result = quiet_run(_shares_household(build), seed=1)
            gifts = result.ledger[result.ledger["kind"] == "gift"].set_index("year")
            charity = result.model_frame.set_index("Year")["Charity"]
            converted = result._in_reporting(result.ledger)[0]
            converted = converted[converted["kind"] == "gift"].set_index("year")["amount"]
            for year, rate in ((2026, 1.4), (2027, 1.5), (2028, 1.4)):
                with self.subTest(household=build.__name__, year=year):
                    self.assertEqual(gifts.loc[year, "currency"], "USD")
                    self.assertAlmostEqual(gifts.loc[year, "amount"], 10_000 / rate, places=2)
                    self.assertAlmostEqual(converted.loc[year], 10_000, places=2)
                    self.assertAlmostEqual(charity.loc[year], 10_000, places=2)

    def test_the_us_return_deducts_the_shares_in_dollars(self):
        """CA$14,000 at 1.40 is US$10,000 of shares, a ninth of 90,000. They are of a foreign fund, whose sale gives ordinary income, so
        the deduction is their cost (IRC §170(e)(1)(A)): a ninth of 30,000."""
        result = quiet_run(_shares_household(us_citizen, amount_annual=14_000), seed=1, years=1, checks="off")
        ((_, member),) = [(a.unique_id, a) for a in result._model.agents if isinstance(a, Person)]
        cash, _, shares = _gifts([member])
        self.assertAlmostEqual(shares, 3_333.33, places=2)
        self.assertEqual(cash, 0)


class TestGiftsOfADonorAbroad(unittest.TestCase):
    """Abe lives in ZZ, is a U.S. citizen of 75 and has accounts in both currencies."""

    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())
        spending = Spending(self.model, base_annual=0)
        self.abe = Person(Family(self.model), "Abe", 75, 100, spending, country="ZZ", citizenships=["US", "ZZ"])
        self.bank = BankAccount(self.abe, company="Bank", balance=100_000, interest_pct=0, currency="ZZD")

    def _shares(self, value: float, currency: str) -> BrokerageAccount:
        lots = [Lot(value, value / 4, 2015)]
        return BrokerageAccount(self.abe, company="Broker", lots=lots, growth_pct=0, currency=currency)

    def test_several_accounts_and_the_rest_in_cash(self):
        """40,000 ZZD wanted: $2,000 of shares (8,000 ZZD), 12,000 ZZD of shares, and 20,000 ZZD in cash. The U.S.
        deducts what the shares cost, a quarter of $5,000, since a sale of a foreign fund gives ordinary income (IRC §170(e)(1)(A))."""
        dollars, local = self._shares(2_000, "USD"), self._shares(12_000, "ZZD")
        gift = Donation(self.abe, "Charity", 40_000, donation_type=DonationType.STOCK)
        self.assertAlmostEqual(gift.make_donation(), 40_000, places=6)
        self.assertEqual((dollars.balance, local.balance, self.bank.balance), (0, 0, 80_000))
        self.assertEqual(gift.property_by_currency, {"USD": 2_000, "ZZD": 12_000})
        self.assertEqual((gift.property_given_this_year, gift.cash_given_this_year), (20_000, 20_000))
        cash, _, shares = _gifts([self.abe])
        self.assertEqual((cash, shares), (5_000, 1_250))
        self.assertIn("Abe donated $10,000 to Charity", [e.message for e in self.model.event_log.list])

    def test_a_gift_to_someone_who_is_no_charity_is_not_deducted(self):
        self._shares(2_000, "USD"), self._shares(12_000, "ZZD")
        gift = Donation(self.abe, "A friend", 16_000, donation_type=DonationType.STOCK, qualified_charity=False)
        gift.make_donation()
        self.assertEqual(_gifts([self.abe]), (0, 0, 0))

    def test_a_gift_straight_from_an_ira(self):
        ira = TraditionalIRA(self.abe, balance=50_000, growth_pct=0, currency="USD")
        gift = Donation(self.abe, "Charity", 40_000, donation_type=DonationType.QCD)
        self.assertEqual(gift.give_from(ira, 6_000, cause="gift"), 6_000)  # up to the room, in dollars
        self.assertEqual((ira.balance, gift.stat_charitable_donations), (44_000, 24_000))
        self.assertEqual(gift.give_from(ira, 100_000, cause="gift"), 4_000)  # the 16,000 ZZD left
        self.assertEqual((ira.balance, gift.stat_charitable_donations), (40_000, 40_000))
        self.assertEqual(gift.give_from(ira, 100_000, cause="gift"), 0)
        self.assertEqual(gift.make_donation(), 40_000)
        self.assertEqual(self.bank.balance, 100_000)

    def test_a_contribution_to_a_fund_in_dollars(self):
        fund = DonorAdvisedFund(self.abe, "Fund", currency="USD")
        self.assertEqual(fund.contribute(8_000), 8_000)
        self.assertEqual((self.bank.balance, fund.balance), (92_000, 2_000))
        self.assertEqual(fund.contributions_by_currency, {"ZZD": 8_000})
        self.assertIn("Abe contributed $2,000 to Fund DAF", [e.message for e in self.model.event_log.list])


if __name__ == "__main__":
    unittest.main()
