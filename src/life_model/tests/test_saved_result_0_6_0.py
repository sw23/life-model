# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A result that life-model 0.6.0 saved as CSV loads.

A return in 0.6.0's ``meta.json`` has no gross line for pensions (nor the two other lines of :data:`NOT_IN_0_6_0`). The test
saves a result and takes those lines out, which leaves the shape that 0.6.0 wrote."""

import json
import tempfile
import unittest
from pathlib import Path

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..results import RunResult
from .spec_helpers import fixture_config

#: The lines of a return that 0.6.0 did not have.
NOT_IN_0_6_0 = ("pensions_and_annuities_gross", "settled_by_estate", "deduction_choice_saving")


class TestSavedResult(unittest.TestCase):
    def setUp(self):
        model = LifeModel(start_year=2026, end_year=2026, seed=1, config=fixture_config())
        person = Person(Family(model), "Alex", 70, 71, Spending(model, 30_000), state="DEFAULT")
        BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
        Pension(person, company="Co", vesting_years=0, benefit_annual=40_000, start_age=65)
        self.saved = model.run()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.saved.to_csv(self.folder)
        path = self.folder / "meta.json"
        meta = json.loads(path.read_text())
        for record in meta["tax_returns"]:
            for name in NOT_IN_0_6_0:
                del record[name]
        path.write_text(json.dumps(meta))
        self.result = RunResult.load(self.folder)
        (self.filed,) = self.result.tax_returns.values()

    def test_the_saved_numbers(self):
        (before,) = self.saved.tax_returns.values()
        self.assertEqual(self.filed.pensions_and_annuities, 40_000)
        self.assertEqual(self.filed.total_tax, before.total_tax)
        self.assertGreater(self.filed.total_tax, 0)
        self.assertEqual(self.result.model_frame["Taxes"].tolist(), self.saved.model_frame["Taxes"].tolist())

    def test_the_lines_the_file_does_not_have(self):
        # The taxable part is all the file knows of the payments.
        self.assertEqual(self.filed.pensions_and_annuities_gross, 40_000)
        self.assertFalse(self.filed.settled_by_estate)
        self.assertEqual(self.filed.deduction_choice_saving, 0)

    def test_the_result_can_be_read_and_saved_again(self):
        self.assertIn("40,000", self.result.explain(2026))
        self.assertEqual(len(self.result.real_terms().tax_returns_frame()), 1)
        again = RunResult.load(self.result.to_csv(self.folder / "again"))
        self.assertEqual(list(again.tax_returns.values()), [self.filed])


if __name__ == "__main__":
    unittest.main()
