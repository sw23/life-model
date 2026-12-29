# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year-end draw where more income lowers the tax.

A single marketplace enrollee of 55 who pays the premium in full, living on monthly IRA draws that leave the year's
income just under the poverty line. The draws owe the 10% additional tax. Below the line there is no premium tax credit
(no advance was paid), at the line the credit is the whole premium (6,000). The year's tax as a function of the December
draw falls off a cliff at the line, so the waterfall's fixed point ``draw = tax(draw)`` has no solution and its iteration
cycles. The draw must be the smallest one that covers the tax it leaves: the one that lifts the income to the line.
"""

import unittest

from ..spec import build_household
from .spec_helpers import spec_of

# The 2026 poverty line for one person in the U.S. data (premium tax credit, line 4 of Form 8962).
POVERTY_LINE_2026 = 15650


PREMIUM = 6000


def _enrollee(income: float, advance_monthly: "float | None", age: int) -> dict:
    """``income``: the year's bills, all paid by IRA draws: the living spending, and the premium net of the advance."""
    premium = PREMIUM - 12 * (advance_monthly or 0)
    return {
        "meta": {"name": "cliff", "start_year": 2026, "end_year": 2026, "default_state": "TX"},
        "people": [
            {
                "id": "alex",
                "name": "Alex",
                "age": age,
                "birth": f"{2026 - age}-01",
                "retirement_age": 50,
                "spending": {"amount_annual": income - premium},
                "accounts": [
                    {"kind": "bank", "balance": 0, "interest_pct": 0},
                    {"kind": "traditional_ira", "balance": 300000, "growth_pct": 0},
                ],
                "insurance": [
                    {
                        "kind": "health",
                        "premium_annual": PREMIUM,
                        "coverage_amount": 1000000,
                        "marketplace": {"slcsp_monthly": 600, "advance_monthly": advance_monthly},
                    }
                ],
            }
        ],
    }


class TestYearEndSaleAfterALoss(unittest.TestCase):
    """Bills sell shares at a loss through the year, and December sells others at a gain for the tax. The 3.8% tax is on
    the gain less the loss (26 USC 1411(c)(1)(A)(iii), Form 8960), so the sale must be sized for that and leave nothing
    in the bank."""

    def test_the_loss_comes_off_the_previewed_gain(self):
        pension = {"kind": "pension", "company": "Plan", "vesting_years": 0, "start_age": 55, "benefit_annual": 240_000}
        shares = {"kind": "brokerage", "growth_pct": 0, "dividend_yield_pct": 0}
        loss = {"value": 30_000, "cost_basis": 45_000, "acquired_year": 2015}
        gain = {"value": 500_000, "cost_basis": 200_000, "acquired_year": 2018}
        person = {
            "id": "alex",
            "name": "Alex",
            "age": 60,
            "retirement_age": 55,
            "spending": {"amount_annual": 276_000},
            "accounts": [{"kind": "bank", "balance": 0, "interest_pct": 0}, pension, {**shares, "lots": [loss, gain]}],
        }
        meta = {"name": "loss", "start_year": 2026, "end_year": 2026, "default_state": "TX"}
        built = build_household(spec_of({"meta": meta, "people": [person]}))
        built.model.checks = "strict"  # no_draw_above_cash_floor, among others
        built.model.run()
        alex = built.people["alex"]
        ret = built.model.tax_returns[2026]
        (account,) = alex.brokerage_accounts
        gains = 60 / 100 * (530_000 - 30_000 - account.balance) - 15_000  # 40% basis on the later lot
        self.assertAlmostEqual(ret.niit, 0.038 * gains, delta=0.01)
        self.assertAlmostEqual(alex.bank_account_balance, 0, delta=0.02)
        self.assertEqual(alex.debt, 0)


class TestYearEndDrawAcrossACreditCliff(unittest.TestCase):
    def _run(self, income: float, advance_monthly: "float | None" = None, age: int = 55):
        built = build_household(spec_of(_enrollee(income, advance_monthly, age)))
        built.model.checks = "strict"  # raises on no_draw_above_cash_floor, among others
        built.model.run()
        model = built.model
        draws = [
            e
            for e in model.event_log.of_kind("pretax_withdrawal")
            if e.month == 12 and (e.cause or "").startswith("fund 2026 taxes")
        ]
        return built, model.tax_returns[2026], draws

    def _check(self, income: float):
        built, ret, draws = self._run(income)
        alex = built.people["alex"]
        (draw,) = draws
        # The monthly draws paid the year's bills; December's lifts the income to the poverty line, no further.
        self.assertAlmostEqual(draw.amount, POVERTY_LINE_2026 - income, delta=0.01)
        self.assertGreaterEqual(ret.agi, POVERTY_LINE_2026)
        self.assertEqual(ret.ptc_fpl_percent, 100)
        # The 10% additional tax on the year's draws, less the credit: a refund.
        self.assertAlmostEqual(ret.premium_tax_credit_allowed, PREMIUM)
        refund = PREMIUM - 0.10 * POVERTY_LINE_2026
        self.assertAlmostEqual(ret.total_tax, -refund, delta=0.01)
        self.assertEqual(alex.debt, 0)
        # What the draw leaves in the bank is its surplus: any smaller draw would owe the additional tax.
        self.assertAlmostEqual(alex.bank_account_balance, draw.amount + refund, delta=0.01)
        self.assertAlmostEqual(draw.details["surplus"], draw.amount, places=6)

    def test_a_cycle_of_two_draws(self):
        # The cycle's draws: 0 (owes 1,520), 1,520 (over the line: owes nothing).
        self._check(15200)

    def test_a_cycle_of_three_draws(self):
        # The cycle's draws: 0 (owes 1,410), 1,410 (still under the line: owes 1,551), 1,551 (over it: owes nothing).
        self._check(14100)

    def test_an_advance_keeps_the_credit_under_the_line(self):
        # 26 CFR 1.36B-2(b)(6): with an advance there is no cliff, so nothing is owed or drawn.
        built, ret, draws = self._run(15200, advance_monthly=500, age=62)
        self.assertEqual(ret.ptc_fpl_percent, 97)
        self.assertEqual((ret.premium_tax_credit_allowed, ret.excess_advance_ptc_repayment), (PREMIUM, 0))
        self.assertEqual((ret.total_tax, draws, built.people["alex"].debt), (0, [], 0))

    def test_a_draw_that_converges_records_no_surplus(self):
        # Well above the line the tax rises with the draw and the fixed point converges as before.
        built, ret, draws = self._run(30000, advance_monthly=500, age=62)
        self.assertGreater(ret.total_tax, 0)
        self.assertEqual(built.people["alex"].debt, 0)
        for draw in draws:
            self.assertNotIn("surplus", draw.details)


if __name__ == "__main__":
    unittest.main()
