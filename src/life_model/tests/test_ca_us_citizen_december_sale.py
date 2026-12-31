# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The December sale of a U.S. citizen in Canada, from a brokerage account there, brings what the year's two taxes need and no more.

The U.S. taxes a foreign fund's change in value each year (IRC §1296(a): the fair market value at the year's end over the adjusted
basis), so a sale adds nothing to the U.S. income of the year: the gain on what is sold is no longer in the value that is left."""

import random
import unittest

import yaml

from ..api import build
from ..model import EventKind
from .test_ca_payroll import employee

ACCEPTED = [
    "foreign_account_default_treatment",
    "fbar_fatca_reporting",
    "us_tax_without_credit",
    "pfic_simplified",
    "fixed_growth",
]


def fund(value: float, cost: float, currency: str = "CAD", year: int = 2010, id: str = "fund", **more) -> dict:
    lots = more.pop("lots", [{"value": value, "cost_basis": cost, "acquired_year": year}])
    account = {"kind": "brokerage", "id": id, "company": "Example Broker", "growth_pct": 0, "dividend_yield_pct": 0}
    return {**account, "currency": currency, "lots": lots, **more}


def citizen(*funds: dict, spending: float = 60000, cash: float = 1000, end: int = 2026) -> dict:
    """Pat, 56, a citizen of both countries in Ontario, with a U.S.-dollar account."""
    banks = [
        {
            "kind": "bank",
            "id": "bank",
            "company": "Community Bank",
            "balance": cash,
            "interest_pct": 0,
            "primary": True,
        },
        {"kind": "bank", "id": "usd", "company": "Community Bank", "balance": 1, "interest_pct": 0, "currency": "USD"},
    ]
    spec = employee(birth="1970-01", age=56, jobs=[], accounts=[*banks, *funds], citizenship=["CA", "US"])
    spec["people"][0]["spending"]["amount_annual"] = spending
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ACCEPTED
    spec["economy"] = {
        "currencies": {"USD": {"inflation_pct": 0}},
        "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}},
        "inflation_pct": 0,
    }
    return spec


class TestTheDecemberSale(unittest.TestCase):
    def left(self, spec: dict) -> float:
        """What is in the banks after the last December, in CAD."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        self.assertEqual(model.event_log.of_kind(EventKind.SHORTFALL_DEBT), [])
        banks = [item for item in model.household.items.values() if type(item).__name__ == "BankAccount"]
        return sum(bank.balance * (1.4 if bank.currency == "USD" else 1) for bank in banks)

    def test_no_cash_is_left_over(self):
        for currency in ("CAD", "USD"):
            for lots in (
                [{"value": 300000, "cost_basis": 100000, "acquired_year": 2010}],
                [{"value": 300000, "cost_basis": 100000, "acquired_year": 2026}],
                [
                    {"value": 40000, "cost_basis": 60000, "acquired_year": 2010},
                    {"value": 260000, "cost_basis": 60000, "acquired_year": 2015},
                ],
            ):
                with self.subTest(currency=currency, lots=lots):
                    self.assertAlmostEqual(self.left(citizen(fund(0, 0, currency, lots=lots))), 0, delta=1.5)

    def test_a_loss(self):
        self.assertAlmostEqual(self.left(citizen(fund(300000, 420000))), 0, delta=1.5)

    def test_without_an_account_in_us_dollars(self):
        spec = citizen(fund(300000, 100000))
        del spec["people"][0]["accounts"][1]
        self.assertAlmostEqual(self.left(spec), 0, delta=1.5)

    def test_two_accounts(self):
        spec = citizen(fund(30000, 10000), fund(200000, 40000, "USD", id="other"))
        self.assertAlmostEqual(self.left(spec), 0, delta=1.5)

    def test_a_joint_account(self):
        spec = citizen(fund(400000, 100000, joint=True))
        bank = {"kind": "bank", "id": "robin_bank", "company": "Credit Union", "balance": 0, "interest_pct": 0}
        spec["people"].append({**spec["people"][0], "id": "robin", "name": "Robin", "accounts": [bank]})
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        self.assertAlmostEqual(self.left(spec), 0, delta=1.5)

    def test_random_households(self):
        """One year, and three years under the invariant checker (``no_draw_above_cash_floor``): the second year's instalments go by
        the first year's tax, and what comes back of them stays in the bank."""
        for seed in range(12):
            draw = random.Random(seed)
            value = draw.choice((400000, 900000))
            cost = value * draw.choice((0.05, 0.2, 0.5))
            holding = fund(value, cost, draw.choice(("CAD", "USD")), draw.choice((2010, 2025)))
            spending = draw.choice((60000, 120000))
            with self.subTest(seed=seed):
                self.assertAlmostEqual(self.left(citizen(holding, spending=spending)), 0, delta=1.5)
                build(yaml.safe_dump(citizen(holding, spending=spending, end=2028)), seed=1, checks="strict").run()


if __name__ == "__main__":
    unittest.main()
