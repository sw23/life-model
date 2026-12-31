# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The top-up tax credit (line 34990) "would apply for the 2025 to 2030 taxation years" (Budget 2025, Tax Measures:
Supplementary Information, "Top-Up Tax Credit")."""

import unittest

from ..countries.ca.config import CAConfigModel
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return

CONFIG = CAConfigModel.load_defaults()


class TestTheYears(unittest.TestCase):
    def credit(self, year: int) -> float:
        """The credit of somebody whose gifts and credit amounts pass the first bracket."""
        facts = T1Facts(age=80, pension=90000, eligible_dependant_income=0.0, cpp_credit_base=60000)
        federal = federal_return(facts, SINGLE, CONFIG.for_year(year, 1.02 ** max(0, year - 2027)).this_year.federal)
        return federal.lines.get("T1:34990", 0.0)

    def test_it_ends_after_2030(self):
        for year in (2026, 2027, 2028, 2030):
            with self.subTest(year=year):
                self.assertGreater(self.credit(year), 0)
        for year in (2031, 2032, 2040):
            with self.subTest(year=year):
                self.assertEqual(self.credit(year), 0)

    def test_the_other_amounts_go_on(self):
        thirty, after = (CONFIG.for_year(year, 1.1).this_year.federal for year in (2030, 2031))
        self.assertEqual(after.model_copy(update={"top_up_rate_pct": 15.0}), thirty)


if __name__ == "__main__":
    unittest.main()
