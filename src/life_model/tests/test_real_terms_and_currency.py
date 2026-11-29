# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``real_terms`` in the API and the CLI (``real_dollars`` and ``--real-dollars`` stay as aliases), and CLI
summaries in the model's reporting currency when it is not the default (Plan 38.6).

A U.S. household reporting in Canadian dollars at a fixed 1.25 CAD per USD: every money column of its summary is
1.25 times the U.S.-dollar run's, the summary names ``CAD``, and the text formats it as ``CA$``. A U.S. summary has
no ``currency`` key, so its JSON and text are unchanged.
"""

import unittest
import warnings

import yaml

from .. import api
from ..spec import example_path
from .test_cli import CliTestCase, invoke, invoke_json


def _in_cad(path, target) -> None:
    data = yaml.safe_load(path.read_text())
    data["meta"]["reporting_currency"] = "CAD"
    data["meta"]["end_year"] = data["meta"]["start_year"] + 2
    # The top-level series are now CAD's: the U.S. accounts' home market needs its own (the validator says so).
    data.setdefault("economy", {})["currencies"] = {"USD": {}}
    data["economy"]["fx"] = {"pairs": {"USD/CAD": {"rate": 1.25}}}
    target.write_text(yaml.safe_dump(data))


class TestRealTerms(unittest.TestCase):
    def test_real_terms_and_its_alias_agree(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            new = api.run(example_path("single_renter"), years=3, real_terms=True)
            old = api.run(example_path("single_renter"), years=3, real_dollars=True)
        self.assertTrue(new.real and old.real)
        self.assertTrue(new.model_frame.equals(old.model_frame))


class TestCliRealTermsAndCurrency(CliTestCase):
    def test_real_terms_flag_and_its_alias(self):
        _, new = invoke_json("run", str(self.spec_path), "--end-year", "2028", "--seed", "1", "--real-terms")
        _, old = invoke_json("run", str(self.spec_path), "--end-year", "2028", "--seed", "1", "--real-dollars")
        self.assertEqual(new["summary"]["dollars"], "real")
        self.assertEqual(new, old)

    def test_a_us_summary_names_no_currency(self):
        _, payload = invoke_json("run", str(self.spec_path), "--end-year", "2028")
        self.assertNotIn("currency", payload["summary"])

    def test_summaries_format_in_the_reporting_currency(self):
        cad = self.tmp / "cad.yaml"
        _in_cad(self.spec_path, cad)
        code, payload = invoke_json("run", str(cad), "--seed", "1")
        self.assertEqual(code, 0)
        summary = payload["summary"]
        self.assertEqual(summary["currency"], "CAD")
        _, usd = invoke_json("run", str(self.spec_path), "--seed", "1", "--end-year", str(summary["years"][1]))
        self.assertAlmostEqual(summary["final_net_worth"], usd["summary"]["final_net_worth"] * 1.25, delta=1.0)
        code, text, _ = invoke("run", str(cad), "--seed", "1")
        self.assertEqual(code, 0)
        self.assertIn("final net worth", text)
        self.assertIn("CA$", text)
        self.assertNotIn(" $", text)
        _, mc = invoke_json("montecarlo", str(cad), "--n", "2", "--seed", "1", "--workers", "1")
        self.assertEqual(mc["summary"]["currency"], "CAD")
        code, text, _ = invoke("compare", str(cad), "--set", "people[0].retirement_age=60", "--seed", "1")
        self.assertEqual(code, 0)
        self.assertIn("CA$", text)


if __name__ == "__main__":
    unittest.main()
