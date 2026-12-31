# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A ``contribute`` event's amount is in the account's currency, a sweep's floor in the person's, and each of the person's banks
converts what it pays."""

import unittest
import warnings

from ..spec import build_household
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import register_fragments, spec_with

#: 1 USD is 2 ZZD.
FX = {"USD/ZZD": (2.0, {})}


def _bank(name: str, balance: float, currency: str) -> dict:
    return {
        "kind": "bank",
        "id": name,
        "balance": balance,
        "interest_pct": 0,
        "currency": currency,
        "primary": name == "home",
    }


class TestAContributionFromTwoCurrencies(unittest.TestCase):
    """Rae, in Zedland, has 1,000 ZZD and 3,000 USD: 7,000 ZZD."""

    def setUp(self):
        register_fragments(self)

    def _swept(self, account: dict, floor: float) -> tuple:
        person = {
            "accounts": [_bank("home", 1000, "ZZD"), _bank("abroad", 3000, "USD"), {**account, "id": "to"}],
            "jobs": [],
            "spending": {"amount_annual": 0, "growth_pct": 0},
            "savings_policy": {"cash_floor": floor, "sweep_to": "to"},
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(spec_with(person), seed=1, config=stub_fx_config(FX))
        built.model.checks = "strict"
        for _ in range(12):
            built.model.step()
        return tuple(round(built.items[name].balance, 2) for name in ("home", "abroad", "to"))

    def test_a_yearly_sweep(self):
        """The floor is in the person's currency: 5,000 of the 7,000 ZZD are above one of 2,000."""
        taxable = {"kind": "brokerage", "balance": 0, "growth_pct": 0, "dividend_yield_pct": 0}
        self.assertEqual(self._swept({**taxable, "currency": "ZZD"}, 2000), (0, 1000, 5000))
        self.assertEqual(self._swept({**taxable, "currency": "USD"}, 2000), (0, 1000, 2500))
        self.assertEqual(self._swept({**taxable, "currency": "ZZD"}, 7000), (1000, 3000, 0))

    def _run(self, account: dict, amount: float, zzd: float = 1000, usd: float = 3000):
        event = {"action": "contribute", "person": "rae", "at": "2026-01", "account": "to", "amount": amount}
        person = {
            "accounts": [_bank("home", zzd, "ZZD"), _bank("abroad", usd, "USD"), {**account, "id": "to"}],
            "jobs": [],
            "spending": {"amount_annual": 0, "growth_pct": 0},
        }
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = build_household(spec_with(person, events=[event]), seed=1, config=stub_fx_config(FX))
        built.model.checks = "strict"
        built.model.step()
        return tuple(round(built.items[name].balance, 2) for name in ("home", "abroad", "to"))

    def test_a_donor_advised_fund(self):
        """The cap is what the banks have in the fund's currency: 7,000 ZZD, not the 4,000 their balances add up to."""
        fund = {"kind": "daf", "growth_pct": 0, "management_fee_pct": 0, "distribution_pct": 0, "currency": "ZZD"}
        self.assertEqual(self._run(fund, 6000), (0, 500, 6000))
        self.assertEqual(self._run(fund, 9000), (0, 0, 7000))
        self.assertEqual(self._run(fund, 5000, zzd=0, usd=6000), (0, 3500, 5000))

    def test_a_fund_in_another_currency_than_the_donors(self):
        """2,500 USD is 5,000 ZZD: all of the 1,000 at home and 2,000 USD."""
        fund = {"kind": "daf", "growth_pct": 0, "management_fee_pct": 0, "distribution_pct": 0}
        fund |= {"country": "US", "currency": "USD"}
        self.assertEqual(self._run(fund, 2500), (0, 1000, 2500))

    def test_another_account(self):
        taxable = {"kind": "brokerage", "balance": 0, "growth_pct": 0, "dividend_yield_pct": 0}
        self.assertEqual(self._run({**taxable, "currency": "ZZD"}, 6000), (0, 500, 6000))
        self.assertEqual(self._run({**taxable, "currency": "USD"}, 2500), (0, 1000, 2500))
        self.assertEqual(self._run({**taxable, "currency": "USD"}, 9000), (0, 0, 3500))


if __name__ == "__main__":
    unittest.main()
