# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""docs/outputs.md describes every key of a return's ``itemized_components``."""

import importlib.util
import unittest
from pathlib import Path

from .. import api
from .ontario_households import quiet_run


class TestItemizedComponentDocs(unittest.TestCase):
    def test_every_component_is_described(self):
        script = Path(__file__).resolve().parents[3] / "scripts" / "generate_outputs_doc.py"
        spec = importlib.util.spec_from_file_location("generate_outputs_doc", script)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        result = quiet_run(api.example_spec("married_homeowners"), years=1, seed=1)
        (tax_return,) = result.tax_returns.values()
        self.assertEqual(set(tax_return.itemized_components), set(generator.ITEMIZED_COMPONENT_DOCS))


if __name__ == "__main__":
    unittest.main()
