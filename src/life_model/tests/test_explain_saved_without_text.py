# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``explain()`` of a saved result whose tables have a text column with nothing in it (no money moved between two
accounts, no event has a cause)."""

import tempfile
import unittest

from ..account.bank import BankAccount
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..results import RunResult
from .test_run_result import HAS_PYARROW


class TestEmptyTextColumns(unittest.TestCase):
    def test_a_loaded_result_explains_the_year_the_same_way(self):
        model = LifeModel(start_year=2026, end_year=2026, seed=1)
        person = Person(Family(model), "Alex", 70, 71, Spending(model, 30000))
        BankAccount(person, company="Bank", balance=50000, interest_pct=0)
        result = model.run()
        self.assertTrue(result.ledger["cause"].notna().any())
        empty = [name for name in ("from_account", "to_account", "source", "sink") if result.ledger[name].isna().all()]
        self.assertTrue(empty)
        for save in (result.to_csv, *([result.to_parquet] if HAS_PYARROW else [])):
            with self.subTest(save=save.__name__), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(RunResult.load(save(tmp)).explain(2026), result.explain(2026))


if __name__ == "__main__":
    unittest.main()
