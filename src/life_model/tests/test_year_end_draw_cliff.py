# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year-end draw where more income lowers the tax.

A single marketplace enrollee with advance premium tax credit payments, living on monthly IRA draws that leave the
year's income just under the poverty line: below the line the credit is lost and every advance payment is repaid
(6,000), at the line it is kept (no tax). The year's tax as a function of the December draw falls off a cliff at the
line, so the waterfall's fixed point ``draw = tax(draw)`` has no solution and its iteration cycles. The draw must be
the smallest one that covers the tax it leaves: the one that lifts the income to the line.
"""

import unittest

from ..spec import build_household
from .spec_helpers import spec_of

# The 2026 poverty line for one person in the U.S. data (premium tax credit, line 4 of Form 8962).
POVERTY_LINE_2026 = 15650


def _enrollee(spending: float) -> dict:
    return {
        "meta": {"name": "cliff", "start_year": 2026, "end_year": 2026, "default_state": "TX"},
        "people": [
            {
                "id": "alex",
                "name": "Alex",
                "age": 62,
                "birth": "1964-01",
                "retirement_age": 60,
                "spending": {"amount_annual": spending},
                "accounts": [
                    {"kind": "bank", "balance": 0, "interest_pct": 0},
                    {"kind": "traditional_ira", "balance": 300000, "growth_pct": 0},
                ],
                "insurance": [
                    {
                        "kind": "health",
                        "premium_annual": 6000,
                        "coverage_amount": 1000000,
                        # The advance pays the whole premium, so the month's bills are the living spending alone.
                        "marketplace": {"slcsp_monthly": 600, "advance_monthly": 500},
                    }
                ],
            }
        ],
    }


class TestYearEndDrawAcrossACreditCliff(unittest.TestCase):
    def _run(self, spending: float):
        built = build_household(spec_of(_enrollee(spending)))
        built.model.checks = "strict"  # raises on no_draw_above_cash_floor, among others
        built.model.run()
        model = built.model
        draws = [
            e
            for e in model.event_log.of_kind("pretax_withdrawal")
            if e.month == 12 and (e.cause or "").startswith("fund 2026 taxes")
        ]
        return built, model.tax_returns[2026], draws

    def _check(self, spending: float):
        built, ret, draws = self._run(spending)
        alex = built.people["alex"]
        (draw,) = draws
        # The monthly draws paid the year's spending; December's lifts the income to the poverty line, no further.
        self.assertAlmostEqual(draw.amount, POVERTY_LINE_2026 - spending, delta=0.01)
        self.assertGreaterEqual(ret.agi, POVERTY_LINE_2026)
        self.assertEqual(ret.ptc_fpl_percent, 100)
        self.assertEqual((ret.excess_advance_ptc_repayment, ret.total_tax), (0, 0))
        self.assertEqual(alex.debt, 0)
        # What the draw leaves in the bank is its surplus: any smaller draw would owe the 6,000 repayment.
        self.assertAlmostEqual(alex.bank_account_balance, draw.amount, places=6)
        self.assertAlmostEqual(draw.details["surplus"], draw.amount, places=6)

    def test_a_cycle_that_overshot_draws_only_what_crosses_the_line(self):
        # The cycle's draws: 0 (owes 6,000), 6,000 (owes 510, would leave 5,490 in the bank), 510 (owes nothing).
        self._check(15200)

    def test_a_cycle_that_undershot_draws_enough_to_cross_the_line(self):
        # The cycle's draws: 0 (owes 6,000), 6,000 (owes 490), 490 (still under the line: owes 6,000, mostly as debt).
        self._check(15000)

    def test_a_draw_that_converges_records_no_surplus(self):
        # Well above the line the tax rises with the draw and the fixed point converges as before.
        built, ret, draws = self._run(30000)
        self.assertGreater(ret.total_tax, 0)
        self.assertEqual(built.people["alex"].debt, 0)
        for draw in draws:
            self.assertNotIn("surplus", draw.details)


if __name__ == "__main__":
    unittest.main()
