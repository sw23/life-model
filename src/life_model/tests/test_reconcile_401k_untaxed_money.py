# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Form 1099-R of a 401(k) in ``reconcile``: box 2a leaves out after-tax contributions and qualified Roth money, which
box 1 has (IRS Instructions for Forms 1099-R and 5498, boxes 1, 2a and 5, and "Designated Roth account distributions")."""

import unittest
import warnings

from ..countries.us.reconcile.reconciliation import reconcile
from ..spec import HouseholdSpec


def _boxes(age, spending, **money):
    """Boxes 1 and 2a of the plan's form for a retiree who lives on it."""
    spec = {
        "spec_version": 2,
        "meta": {"name": "plan", "start_year": 2026, "end_year": 2026, "default_state": "FL"},
        "economy": {"mode": "fixed", "inflation_pct": 0},
        "people": [
            {
                "id": "alex",
                "name": "Alex",
                "age": age,
                "retirement_age": 55,
                "spending": {"amount_annual": spending},
                "accounts": [
                    {"kind": "bank", "balance": 0, "interest_pct": 0},
                    {"kind": "401k", "id": "plan", "growth_pct": 0, **money},
                ],
            }
        ],
        "actuals": {2026: {"documents": [{"form": "1099-R", "person": "alex", "boxes": {"1": 1, "2a": 1}}]}},
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = reconcile(HouseholdSpec.model_validate(spec), 2026)
    return [round(item.simulated) for item in report.lines if "1099-R" in item.section]


class TestBox2a(unittest.TestCase):
    def test_after_tax_contributions(self):
        # 80% of the after-tax money is contributions.
        paid, taxable = _boxes(62, 10_000, pretax_balance=0, after_tax_balance=50_000, after_tax_basis=40_000)
        self.assertEqual((paid, taxable), (10_000, 2_000))

    def test_qualified_roth_money(self):
        self.assertEqual(_boxes(62, 10_000, pretax_balance=0, roth_balance=50_000, roth_basis=10_000), [10_000, 0])

    def test_pretax_money_is_taxable_in_full(self):
        paid, taxable = _boxes(62, 10_000, pretax_balance=50_000)
        self.assertEqual(paid, taxable)
        self.assertGreaterEqual(paid, 10_000)


if __name__ == "__main__":
    unittest.main()
