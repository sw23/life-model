# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The estate valued in one currency: balances in other currencies are converted before they are summed.

**The estate.** Pat, 80, lives in Texas and dies in January 2026, leaving a $10,000,000 USD bank and a
40,000,000 ZZD bank; the rate is 4 ZZD per dollar, so the ZZD bank is worth $10,000,000. The federal exemption is
set to $15,000,000 and the rate is 40%. The reporting currency is USD.

**To a child, by hand.** Gross estate $10,000,000 + 40,000,000 / 4 = **$20,000,000**, no marital share, so the
taxable base is $20,000,000 and the tax (20,000,000 - 15,000,000) x 40% = **$2,000,000**. Summing the balances as
they stand would give a 50,000,000 base and a $14,000,000 tax.

**To a spouse, with the ZZD bank designated to the child.** Gross $20,000,000; the residual USD bank passes to the
spouse, a marital share of **$10,000,000**, so the taxable base is **$10,000,000**, under the exemption: no tax. Summed
as they stand, the base would be 50,000,000 - 10,000,000 = 40,000,000 and the tax $10,000,000.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config

EXEMPTION, RATE_PCT = 15_000_000, 40.0
ZZD_PER_USD = 4.0


class TestAnEstateInTwoCurrencies(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        config = stub_fx_config()
        config.apply_scenario("exemption", {"tax": {"federal": {"estate_tax_exemption": EXEMPTION}}})
        config.model.tax.federal.estate_tax_rate = RATE_PCT
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        family = Family(self.model)
        self.pat = Person(
            family,
            "Pat",
            80,
            65,
            Spending(self.model, base_annual=0),
            state="TX",
            mortality_mode=MortalityMode.FIXED_AGE,
            death_age=80,
        )
        self.kid = Person(family, "Kid", 50, 65, Spending(self.model, base_annual=0), state="TX")
        BankAccount(self.pat, company="USD Bank", balance=10_000_000, interest_pct=0.0)
        self.zzd_bank = BankAccount(self.pat, company="ZZ Bank", balance=40_000_000, interest_pct=0.0, currency="ZZD")
        BankAccount(self.kid, company="Kid Bank", balance=0, interest_pct=0.0)

    def _run(self) -> float:
        """Run the year; the estate tax paid, in dollars."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()
        self.assertTrue(self.pat.is_deceased)
        frame = self.model.ledger.to_frame()
        paid = frame[frame.sink == "IRS: estate tax"]
        return sum(
            amount / ZZD_PER_USD if currency == "ZZD" else amount
            for amount, currency in zip(paid.amount, paid.currency, strict=True)
        )

    def test_the_tax_is_on_the_converted_estate(self):
        self.assertAlmostEqual(self._run(), 2_000_000, places=2)
        events = " | ".join(e.message for e in self.model.event_log.list)
        self.assertIn("Estate tax of $2,000,000", events)

    def test_the_marital_share_is_converted_too(self):
        sam = Person(self.pat.family, "Sam", 78, 65, Spending(self.model, base_annual=0), state="TX")
        BankAccount(sam, company="Sam Bank", balance=0, interest_pct=0.0)
        self.pat.get_married(sam)
        self.zzd_bank.beneficiary = self.kid
        self.assertEqual(self._run(), 0.0)
        self.assertIs(self.zzd_bank.person, self.kid)
        events = " | ".join(e.message for e in self.model.event_log.list)
        self.assertNotIn("Estate tax", events)


if __name__ == "__main__":
    unittest.main()
