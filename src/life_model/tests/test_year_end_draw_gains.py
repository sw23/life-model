# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year-end draw in a year with capital gains or losses.

A single person of 62 in Texas with a pension of 90,000 in 2026. With a net capital loss of 3,000 or more the return
deducts 3,000 (26 USC 1211(b)): taxable income 90,000 - 3,000 - 16,100 = 70,900, and the tax is 1,240 + 4,560 + 22% of
20,500 = 10,310 (Rev. Proc. 2025-32: 10% to 12,400, 12% to 50,400, then 22%). Whatever pays that tax in December, and
whatever was sold before it, the household has to end the year with nothing in the bank and no debt.
"""

import unittest
from unittest import mock

from ..countries.us.tax_unit import TaxUnit
from ..invariants import InvariantError
from ..people.payment_unit import PaymentUnit
from ..spec import build_household
from .spec_helpers import spec_of

PENSION = 90_000
TAX = 10_310
STILL = {"bond_return_pct": 0}
IRA_FIRST = ["cash", "fixed_income", "tax_free_basis", "tax_deferred", "taxable", "tax_free_earnings", "reserve"]


def fund(value: float, basis: float, *, reserve: bool = False, id: str = "fund") -> dict:
    return {
        "kind": "fixed_income",
        "id": id,
        "instrument": "bond_fund",
        "face": value,
        "cost_basis": basis,
        "rate_pct": 0,
        "purchased": "2015-01",
        "reserve": reserve,
    }


def shares(value: float, basis: float) -> dict:
    lot = {"value": value, "cost_basis": basis, "acquired_year": 2015}
    return {"kind": "brokerage", "id": "shares", "growth_pct": 0, "dividend_yield_pct": 0, "lots": [lot]}


def household(accounts: list, spending: float, *, order: "list | None" = None):
    person = {
        "id": "alex",
        "name": "Alex",
        "age": 62,
        "retirement_age": 55,
        "spending": {"amount_annual": spending},
        "accounts": [
            {"kind": "bank", "balance": 0, "interest_pct": 0},
            {"kind": "pension", "company": "Plan", "vesting_years": 0, "start_age": 55, "benefit_annual": PENSION},
            *accounts,
        ],
    }
    meta = {"name": "gains", "start_year": 2026, "end_year": 2026, "default_state": "TX"}
    built = build_household(spec_of({"meta": meta, "economy": STILL, "people": [person], "withdrawal_order": order}))
    built.model.checks = "strict"
    return built


class TestYearEndDrawNetsTheYearsGains(unittest.TestCase):
    def check(self, built, tax: float = TAX, carryforward: float = 0.0):
        alex = built.people["alex"]
        alex.capital_loss_carryforward = carryforward
        built.model.run()
        ret = built.model.tax_returns[2026]
        self.assertAlmostEqual(ret.total_tax, tax, delta=0.01)
        self.assertAlmostEqual(alex.bank_account_balance, 0, delta=0.02)
        self.assertAlmostEqual(alex.debt, 0, delta=0.01)
        return alex, ret

    def test_a_loss_beyond_the_limit_is_not_deducted_from_the_draw(self):
        # 40,000 of bills from a fund worth half its cost: a loss of 40,000 by December, of which 3,000 counts.
        alex, ret = self.check(household([fund(800_000, 1_600_000)], PENSION + 40_000))
        self.assertAlmostEqual(ret.capital_gain_or_loss, -3_000)
        self.assertAlmostEqual(alex.fixed_income_holdings[0].balance, 800_000 - 40_000 - TAX, delta=0.02)

    def test_a_reserve_sold_last_is_netted_too(self):
        alex, ret = self.check(household([fund(800_000, 1_600_000, reserve=True)], PENSION + 40_000))
        self.assertAlmostEqual(ret.capital_gain_or_loss, -3_000)
        self.assertAlmostEqual(alex.capital_loss_carryforward, 40_000 + TAX - 3_000, delta=0.02)

    def test_a_carryforward_covers_the_gains_of_every_step(self):
        # Three quarters of each sale is gain: 30,000 by December, and 7,732.50 on the sale for the tax.
        gain = 0.75 * (40_000 + TAX)
        for reserve in (False, True):
            with self.subTest(reserve=reserve):
                built = household([fund(800_000, 200_000, reserve=reserve)], PENSION + 40_000)
                alex, ret = self.check(built, carryforward=60_000)
                self.assertAlmostEqual(ret.capital_loss_carryforward_used, gain, delta=0.02)
                self.assertAlmostEqual(alex.capital_loss_carryforward, 60_000 - gain - 3_000, delta=0.02)

    def test_an_ira_drawn_before_the_brokerage(self):
        # The fund is spent by December, at a loss. What the IRA pays is income: g = tax(90,000 + 20,000 + g - 3,000),
        # with 22% up to 105,700 and 24% above: g = 1,240 + 4,560 + 12,166 + 24% of (90,900 + g - 105,700).
        ira = {"kind": "traditional_ira", "balance": 600_000, "growth_pct": 0}
        built = household([fund(20_000, 120_000), ira, shares(300_000, 300_000)], PENSION + 40_000, order=IRA_FIRST)
        tax = (17_966 - 0.24 * 14_800) / 0.76
        alex, _ = self.check(built, tax=tax)
        self.assertAlmostEqual(alex.brokerage_balance, 300_000, delta=0.02)

    def test_the_sales_own_loss_lowers_the_tax(self):
        # Nothing is sold before December: the loss on the sale that pays the tax is the year's only one.
        alex, _ = self.check(household([fund(100_000, 200_000)], PENSION))
        self.assertAlmostEqual(alex.fixed_income_holdings[0].balance, 100_000 - TAX, delta=0.02)

    def test_the_interest_a_cd_forfeits_lowers_the_tax(self):
        cd = {"kind": "fixed_income", "instrument": "cd", "face": 100_000, "rate_pct": 6, "reserve": False}
        cd |= {"purchased": "2026-01", "maturity": "2029-01", "early_withdrawal_penalty_months": 12}
        built = household([cd], PENSION)
        built.model.run()
        alex = built.people["alex"]
        ret = built.model.tax_returns[2026]
        self.assertAlmostEqual(alex.bank_account_balance, 0, delta=0.02)
        self.assertEqual(alex.debt, 0)
        # The CD pays the tax after forfeiting 6% of what is cashed, and the forfeited interest is deducted.
        self.assertAlmostEqual(ret.total_tax, 1_240 + 4_560 + 0.22 * (ret.agi - 16_100 - 50_400), delta=0.01)

    def test_the_tax_asked_after_the_netting_is_the_settled_one(self):
        built = household([shares(300_000, 300_000)], PENSION)
        alex = built.people["alex"]
        coordinator = TaxUnit([alex]).coordinator
        alex.income.add_wages(100_000, 0)
        alex.capital_loss_carryforward = 60_000
        before = coordinator.tax_with()
        self.assertEqual(alex.capital_loss_carryforward, 60_000)
        coordinator.realize_gains()
        self.assertAlmostEqual(alex.capital_loss_carryforward, 57_000)
        self.assertAlmostEqual(coordinator.tax_with(), before)


class TestTheCashFloorCheckReadsEveryDraw(unittest.TestCase):
    """``no_draw_above_cash_floor`` holds for a bond fund as for shares."""

    def test_a_redemption_that_leaves_cash_is_flagged(self):
        sized = PaymentUnit._size_redemption

        def too_much(self, source, bills):
            amount, surplus = sized(self, source, bills)
            return (amount + 500 if amount > 0 else amount), surplus

        for reserve in (False, True):
            built = household([fund(800_000, 800_000, reserve=reserve)], PENSION)
            with (
                self.subTest(reserve=reserve),
                mock.patch.object(PaymentUnit, "_size_redemption", too_much),
                self.assertRaisesRegex(InvariantError, "no_draw_above_cash_floor"),
            ):
                built.model.run()


if __name__ == "__main__":
    unittest.main()
