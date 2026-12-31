# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A gift of shares in U.S. dollars is worth, on a Canadian return, what it was at its date's exchange rate.

Guide T4037, on capital property in a foreign currency: "In general, the foreign currency amount should be converted using the Bank
of Canada exchange rate in effect on the day of the transaction".
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.facts import _given
from .test_ca_payroll import employee


def giver(rates: dict, kind: str = "stock") -> dict:
    """Pat earns 80,000 and gives 10,000 of long-term shares in January."""
    lots = [{"value": 100000, "cost_basis": 40000, "acquired_year": 2015}]
    fund = {"kind": "brokerage", "id": "us", "company": "Example Brokerage", "currency": "USD", "lots": lots}
    gift = {
        "kind": "donation",
        "id": "gift",
        "charity": "Community Fund",
        "amount_annual": 10000,
        "donation_type": kind,
    }
    spec = employee(giving=[gift])
    spec["people"][0]["accounts"] += [{**fund, "growth_pct": 0, "dividend_yield_pct": 0}]
    spec["meta"]["end_year"] = 2026
    spec["meta"]["accepted_warnings"] += ["fixed_growth"]
    spec["economy"] = {"inflation_pct": 0, "currencies": {"USD": {"inflation_pct": 0}}}
    spec["economy"]["fx"] = {"cost_pct": 0, "pairs": {"USD/CAD": {"mode": "path", "rate": 1.4, "paths": rates}}}
    return spec


class TestTheValueOfAGift(unittest.TestCase):
    def claimed(self, rates: dict, **fields) -> "tuple[float, float]":
        """What the return claims, and what the ledger says was given, in January's Canadian dollars."""
        model = build(yaml.safe_dump(giver(rates, **fields)), seed=1, checks="strict")
        model.run()
        federal = model.household.people["pat"].profile("CA").returns[2026].detail.federal.detail
        (gift,) = [entry for entry in model.ledger.entries if entry.kind == "gift"]
        self.assertEqual(gift.month, 1)
        return federal.gifts_first_tier + federal.gifts_above, gift.amount * (1.4 if gift.currency == "USD" else 1)

    def test_shares(self):
        """The dollar at 1.40 in January and 1.60 in December, or as it was."""
        for rates in ({}, {"2026-12": 1.6}, {f"2026-{month:02}": 1.6 for month in range(2, 13)}):
            with self.subTest(rates=len(rates)):
                claimed, given = self.claimed(rates)
                self.assertAlmostEqual(claimed, given, places=2)
                self.assertAlmostEqual(given, 10000, places=2)

    def test_cash(self):
        claimed, given = self.claimed({"2026-12": 1.6}, kind="cash")
        self.assertAlmostEqual(claimed, given, places=2)
        self.assertAlmostEqual(given, 10000, places=2)

    def test_a_donor_with_another_currency(self):
        """Gifts are made in the first month of the year, whatever the donor's own currency is: USD 10,000 at 1.40, when December comes too."""
        for kind in ("cash", "stock"):
            with self.subTest(kind=kind):
                model = build(yaml.safe_dump(giver({"2026-12": 1.6}, kind=kind)), seed=1)
                pat = model.household.people["pat"]
                pat.currency = "USD"
                for _ in range(11):
                    model.step()
                    self.assertAlmostEqual(_given(pat, 2026), 14000, places=2)


if __name__ == "__main__":
    unittest.main()
