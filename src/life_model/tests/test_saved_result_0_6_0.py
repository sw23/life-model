# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A result that life-model 0.6.0 saved loads.

``fixtures/result_0_6_0`` is the CSV output of 0.6.0 (``life-model run --format csv --seed 1``) for a synthetic retiree of 70
in 2026 with a pension of 40,000. Its return has no gross line for pensions."""

import json
import tempfile
import unittest
from pathlib import Path

from ..countries.us.tax.return_record import TaxReturn
from ..results import RunResult

SAVED = Path(__file__).parent / "fixtures" / "result_0_6_0"


class TestSavedResult(unittest.TestCase):
    def setUp(self):
        self.result = RunResult.load(SAVED)
        (self.filed,) = self.result.tax_returns.values()

    def test_the_saved_numbers(self):
        # 40,000 less the 16,100 standard deduction, 2,050 for age and the 6,000 senior deduction leaves 15,850:
        # 1,240 and 12% of 3,450.
        self.assertEqual(self.filed.pensions_and_annuities, 40_000)
        self.assertEqual((self.filed.taxable_income, self.filed.total_tax), (15_850, 1_654))
        frame = self.result.model_frame.set_index("Year")
        self.assertEqual(frame.loc[2026, "Taxes"], 1_654)
        self.assertEqual(self.result.seed, 1)

    def test_the_lines_the_file_does_not_have(self):
        (record,) = json.loads((SAVED / "meta.json").read_text())["tax_returns"]
        missing = {"pensions_and_annuities_gross", "settled_by_estate", "deduction_choice_saving"}
        self.assertEqual(set(TaxReturn.__dataclass_fields__) - set(record), missing)
        # The taxable part is all the file knows of the payments.
        self.assertEqual(self.filed.pensions_and_annuities_gross, 40_000)
        self.assertFalse(self.filed.settled_by_estate)
        self.assertEqual(self.filed.deduction_choice_saving, 0)

    def test_the_result_can_be_read_and_saved_again(self):
        self.assertIn("40,000", self.result.explain(2026))
        self.assertEqual(self.result.tax_returns_frame()["total_tax"].tolist(), [1_654])
        self.assertAlmostEqual(self.result.real_terms().tax_returns_frame()["total_tax"].iloc[0], 1_654)
        with tempfile.TemporaryDirectory() as folder:
            again = RunResult.load(self.result.to_csv(folder))
        self.assertEqual(list(again.tax_returns.values()), [self.filed])


if __name__ == "__main__":
    unittest.main()
