# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A saved result with a field that this version does not know on a tax return: ``RunResult.load`` says that a later version wrote
it, and which field it is."""

import json
import tempfile
import unittest
from pathlib import Path

import yaml

from .. import api
from ..results import RunResult
from .spec_helpers import minimal

CANADIAN = Path(__file__).parent / "goldens" / "households" / "ca_pension_split_2026" / "spec.yaml"


class TestResultOfALaterVersion(unittest.TestCase):
    def _saved(self, spec: dict) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        api.run(spec, seed=1).to_csv(folder.name)
        return Path(folder.name)

    def _doctored(self, folder: Path, meta: dict, record: dict) -> None:
        """Loading ``meta`` with a new field on ``record``, a part of it."""
        record["wealth_tax"] = 5.0
        try:
            (folder / "meta.json").write_text(json.dumps(meta))
            with self.assertRaises(api.invalid_input()) as caught:
                RunResult.load(folder)
        finally:
            del record["wealth_tax"]
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("written by a later version of life-model", str(caught.exception))
        self.assertIn("'wealth_tax'", str(caught.exception))

    def test_a_us_return_and_its_parts(self):
        data = minimal(residency=[{"state": "CA"}, {"from": "2026-07", "state": "NY"}])
        data["meta"]["end_year"] = 2026
        folder = self._saved(data)
        meta = json.loads((folder / "meta.json").read_text())
        (record,) = meta["tax_returns"]
        state = record["state_return"]
        for name, part in {
            "return": record,
            "FICA": record["fica"][0],
            "state": state,
            "part": state["parts"][0],
        }.items():
            with self.subTest(name):
                self._doctored(folder, meta, part)
        (folder / "meta.json").write_text(json.dumps(meta))
        self.assertEqual(len(RunResult.load(folder).tax_returns), 1)

    def test_a_return_of_another_country(self):
        folder = self._saved(yaml.safe_load(CANADIAN.read_text()))
        meta = json.loads((folder / "meta.json").read_text())
        self._doctored(folder, meta, meta["tax_results"][0])
        (folder / "meta.json").write_text(json.dumps(meta))
        self.assertTrue(RunResult.load(folder).tax_returns.results)


if __name__ == "__main__":
    unittest.main()
