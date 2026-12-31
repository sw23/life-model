# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A contribution to a donor-advised fund in another currency than the bank's pays the exchange spread
(``economy.fx.cost_pct``) as every other conversion does: the fund gets what the donor gives, and the spread is a cost
beside the gift."""

import unittest

from ..account.bank import BankAccount
from ..charity.daf import DonorAdvisedFund
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config


class TestSpreadOfAFundContribution(unittest.TestCase):
    """Abe lives in ZZ and gives in ZZD to a fund in dollars."""

    def setUp(self):
        register_stub_countries(self)

    def _donor(self, *banks: tuple[str, float], cost_pct: float = 1, rate: float = 4):
        config = stub_fx_config({"USD/ZZD": (rate, {})})
        config.apply_scenario("spread", {"economy": {"fx": {"cost_pct": cost_pct}}})
        model = LifeModel(
            start_year=2026, end_year=2026, seed=1, config=config, reporting_currency="ZZD", checks="strict"
        )
        abe = Person(Family(model), "Abe", 50, 100, Spending(model, base_annual=0), country="ZZ")
        accounts = [
            BankAccount(abe, company="Bank", balance=balance, interest_pct=0, currency=currency)
            for currency, balance in banks
        ]
        return model, DonorAdvisedFund(abe, "Fund", growth_rate=7, currency="USD"), accounts

    def _posted(self, model) -> list[tuple[str, str, float]]:
        frame = model.ledger.to_frame()
        rows = frame[frame["cause"] == "DAF contribution"]
        return [(row.kind, row.currency, row.amount) for row in rows.itertuples()]

    def test_the_spread_is_posted_beside_the_gift(self):
        """8,000 ZZD given is $2,000 for the fund, and takes 8,000/0.99 ZZD to deliver."""
        model, fund, (bank,) = self._donor(("ZZD", 100_000))
        self.assertAlmostEqual(fund.contribute(8_000), 8_000, places=8)
        self.assertAlmostEqual(fund.balance, 2_000, places=8)
        self.assertAlmostEqual(fund.stat_contributions_this_year, 8_000, places=8)
        self.assertAlmostEqual(fund.contributions_by_currency["ZZD"], 8_000, places=8)
        self.assertAlmostEqual(bank.balance, 100_000 - 8_000 / 0.99, places=8)
        gift, spread = self._posted(model)
        self.assertEqual((gift[:2], spread[:2]), (("gift", "ZZD"), ("fx_cost", "ZZD")))
        self.assertAlmostEqual(gift[2], 8_000, places=8)
        self.assertAlmostEqual(spread[2], 8_000 / 0.99 - 8_000, places=8)

    def test_a_bank_in_the_currency_of_the_fund_converts_nothing(self):
        model, fund, (bank,) = self._donor(("USD", 5_000))
        self.assertEqual(fund.contribute(8_000), 8_000)
        self.assertEqual((bank.balance, fund.balance), (3_000, 2_000))
        self.assertEqual(self._posted(model), [("gift", "USD", 2_000)])

    def test_a_bank_that_cannot_pay_it_all(self):
        """4,000 ZZD in the bank delivers 3,960 of them."""
        _, fund, (bank,) = self._donor(("ZZD", 4_000))
        self.assertAlmostEqual(fund.contribute(8_000), 3_960, places=8)
        self.assertEqual(bank.balance, 0)
        self.assertAlmostEqual(fund.balance, 990, places=8)
        self.assertAlmostEqual(fund.contributions_by_currency["ZZD"], 3_960, places=8)

    def test_money_is_conserved_with_banks_in_both_currencies(self):
        """12,000 ZZD: 2,000 dollars from one bank (8,000 ZZD), and 4,000/0.99 ZZD from the other."""
        model, fund, (dollars, local) = self._donor(("USD", 2_000), ("ZZD", 50_000))
        LifeEvents(model, [LifeEvent(2026, "Contribution", fund.contribute, 12_000)])
        result = model.run()
        self.assertEqual(dollars.balance, 0)
        self.assertAlmostEqual(local.balance, 50_000 - 4_000 / 0.99, places=6)
        self.assertAlmostEqual(fund.stat_total_contributions, 12_000, places=6)
        self.assertTrue(all(record.ok() for record in result.conservation()))

    def test_no_spread_costs_nothing(self):
        """To the last digit, also at a rate that does not convert back to the same number."""
        model, fund, (bank,) = self._donor(("ZZD", 100_000), cost_pct=0, rate=1.37)
        self.assertEqual(fund.contribute(8_000.1), 8_000.1)
        self.assertEqual(bank.balance, 100_000 - 8_000.1)
        self.assertEqual(fund.balance, model.fx.convert(8_000.1, "ZZD", "USD"))
        self.assertEqual(self._posted(model), [("gift", "ZZD", 8_000.1)])


if __name__ == "__main__":
    unittest.main()
