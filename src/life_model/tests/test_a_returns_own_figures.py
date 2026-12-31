# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What one country's return posts on the income ledger for itself is on no other country's return (``TaxSystem.return_sources``).

A U.S. return nets a capital loss and deducts at most $3,000 of it (IRC §1211(b)): two entries on the ledger. The other country has the
loss by its own rule."""

import unittest

from ..cross_border import entries_for, entries_seen
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import RESIDENT, Segment
from .stub_countries import register_stub_countries
from .test_ca_us_citizen_december_sale import citizen, fund
from .test_ca_us_citizens_joint_fund import ran


class TestAReturnsOwnFigures(unittest.TestCase):
    def test_the_entries_a_country_has_to_do_with(self):
        entries = [
            IncomeEntry(IncomeType.WAGES, 100.0, source="wages"),
            IncomeEntry(IncomeType.ORDINARY, -3000.0, source="capital_loss_deduction"),
        ]
        self.assertEqual(entries_for("CA", entries), entries[:1])
        self.assertEqual(entries_for("US", entries), entries)
        seen = entries_seen("CA", [Segment(RESIDENT, 1, 12)], entries, current_month=12)
        self.assertEqual([one.entry for one in seen], entries[:1])

    def test_a_stub_countrys_own_figures(self):
        zz, _ = register_stub_countries(self)
        zz.return_sources = frozenset({"zz_allowance"})
        entries = [IncomeEntry(IncomeType.ORDINARY, -500.0, source="zz_allowance")]
        self.assertEqual((entries_for("ZZ", entries), entries_for("ZY", entries)), (entries, []))

    def test_a_loss_in_canada(self):
        """The first lot, sold for the year's bills, has lost CAD 20,000. Canada has the cost of the two by their average."""
        lots = [
            {"value": 40000, "cost_basis": 60000, "acquired_year": 2010},
            {"value": 260000, "cost_basis": 60000, "acquired_year": 2015},
        ]
        model, _ = ran(citizen(fund(0, 0, lots=lots)))
        items = model.household.people["pat"].profile("CA").returns[2026].detail.income.items
        self.assertEqual({item.entry.source for item in items if item.amount}, {"acb_pool"})


if __name__ == "__main__":
    unittest.main()
