# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What one country's return posts on the income ledger for itself is on no other country's return (``TaxSystem.return_sources``).

A U.S. return nets a capital loss and deducts at most $3,000 of it (IRC §1211(b)): two entries on the ledger. The other country has the
loss by its own rule."""

import unittest

from ..cross_border import entries_for, entries_seen
from ..model import LifeModel
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import RESIDENT, Segment
from .stub_countries import register_stub_countries, stub_fx_config
from .test_ca_us_citizen_december_sale import citizen, fund
from .test_ca_us_citizens_joint_fund import ran


class TestAReturnsOwnFigures(unittest.TestCase):
    def test_the_entries_a_country_has_to_do_with(self):
        entries = [
            IncomeEntry(IncomeType.WAGES, 100.0, source="wages"),
            IncomeEntry(IncomeType.ORDINARY, -3000.0, source="capital_loss_deduction"),
        ]
        model = LifeModel(start_year=2026, end_year=2026, default_country="CA")
        model.register_country("US")
        self.assertEqual(entries_for("CA", entries, model), entries[:1])
        self.assertEqual(entries_for("US", entries, model), entries)
        seen = entries_seen("CA", [Segment(RESIDENT, 1, 12)], entries, current_month=12, model=model)
        self.assertEqual([one.entry for one in seen], entries[:1])

    def test_only_the_countries_of_the_model_are_asked(self):
        zz, zy = register_stub_countries(self)
        zz.return_sources = zy.return_sources = frozenset({"allowance"})
        entries = [IncomeEntry(IncomeType.ORDINARY, -500.0, source="allowance")]
        model = LifeModel(start_year=2026, end_year=2026, config=stub_fx_config())
        self.assertEqual(entries_for("US", entries, model), entries)
        model.register_country("ZY")
        self.assertEqual(entries_for("US", entries, model), [])

    def test_the_ira_deduction(self):
        """The return cuts it at the year's end by entries of the same source (IRC §219(g)): they are no income of another return."""
        model = LifeModel(start_year=2026, end_year=2026, default_country="CA")
        model.register_country("US")
        entries = [IncomeEntry(IncomeType.ORDINARY, amount, source="ira_deduction") for amount in (-7000.0, 7000.0)]
        self.assertEqual(entries_for("CA", entries, model), [])

    def test_a_stub_countrys_own_figures(self):
        zz, _ = register_stub_countries(self)
        zz.return_sources = frozenset({"zz_allowance"})
        entries = [IncomeEntry(IncomeType.ORDINARY, -500.0, source="zz_allowance")]
        model = LifeModel(start_year=2026, end_year=2026, config=stub_fx_config())
        for country in ("ZZ", "ZY"):
            model.register_country(country)
        self.assertEqual((entries_for("ZZ", entries, model), entries_for("ZY", entries, model)), (entries, []))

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
