# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved and loaded result keeps its reporting currency and its summary; a U.S. one is saved without new fields."""

import json
import tempfile
import unittest
from pathlib import Path

from .. import api
from ..model import LifeModel
from ..results import RunResult
from .ontario_households import ontario, quiet_run, two_currencies


def _reloaded(result) -> RunResult:
    with tempfile.TemporaryDirectory() as tmp:
        return RunResult.load(result.to_csv(tmp))


class TestLoadedResult(unittest.TestCase):
    def test_a_canadian_result_stays_in_canadian_dollars(self):
        for spec in (ontario(), two_currencies()):
            result = quiet_run(spec)
            loaded = _reloaded(result)
            self.assertEqual(api.summarize(loaded)["currency"], "CAD")
            self.assertEqual(loaded.explain(2026), result.explain(2026))
            self.assertIn("CA$95,000", loaded.explain(2026))

    def test_a_result_saved_with_only_its_spec_reads_the_currency_from_it(self):
        result = quiet_run(ontario())
        with tempfile.TemporaryDirectory() as tmp:
            result.to_csv(tmp)
            meta = json.loads((Path(tmp) / "meta.json").read_text())
            del meta["reporting_currency"]
            (Path(tmp) / "meta.json").write_text(json.dumps(meta))
            self.assertEqual(api.summarize(RunResult.load(tmp))["currency"], "CAD")

    def test_a_model_built_without_a_spec_keeps_its_currency(self):
        model = LifeModel(start_year=2026, end_year=2026, reporting_currency="CAD")
        self.assertEqual(_reloaded(model.run())._reporting_currency(), "CAD")

    def test_the_summary_of_a_loaded_result_is_the_same(self):
        for spec in (ontario(end_year=2034), api.example_spec("single_renter")):
            result = quiet_run(spec, seed=1)
            summary = api.summarize(result)
            self.assertIn("lowest_cash_retired", summary)
            loaded = api.summarize(_reloaded(result))
            self.assertEqual(list(loaded), list(summary))
            self.assertEqual(loaded["lowest_cash_retired"], summary["lowest_cash_retired"])

    def test_a_us_result_is_saved_with_no_new_fields(self):
        result = quiet_run(api.example_spec("single_renter"), years=1, seed=1)
        self.assertEqual(list(result._meta()), ["seed", "real", "deflators", "money_columns", "spec", "tax_returns"])


if __name__ == "__main__":
    unittest.main()
