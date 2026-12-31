# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Parquet export of a result with month-end rows."""

import tempfile
import unittest

from .. import api
from ..results import RunResult
from .ontario_households import quiet_run
from .test_run_result import HAS_PYARROW, SKIP_NO_PYARROW


@unittest.skipUnless(HAS_PYARROW, SKIP_NO_PYARROW)
class TestMonthlyParquet(unittest.TestCase):
    def test_a_us_household_exports_its_months(self):
        result = quiet_run(api.example_spec("single_renter"), years=2, seed=1, collect="month")
        with tempfile.TemporaryDirectory() as tmp:
            loaded = RunResult.load(result.to_parquet(tmp))
        column = "Standard Deduction Taken"  # 0 until the year's return is settled, then whether it was taken
        self.assertEqual(loaded.monthly_frame[column].tolist(), [bool(v) for v in result.monthly_frame[column]])
        self.assertEqual(loaded.monthly_frame["Net Worth"].tolist(), result.monthly_frame["Net Worth"].tolist())


if __name__ == "__main__":
    unittest.main()
