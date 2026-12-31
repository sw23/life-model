# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``INHERITED_PRETAX_YEARS``, the name 0.6.0 had for the years an inherited account lasts, wherever it could be imported."""

import importlib
import unittest
import warnings


class TestInheritedPretaxYears(unittest.TestCase):
    def test_every_path(self):
        for path in (
            "life_model.countries.us.accounts",
            "life_model.countries.us.agents.inherited",
            "life_model.account.inherited",
            "life_model.limits",
        ):
            with self.subTest(path=path), warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                self.assertEqual(importlib.import_module(path).INHERITED_PRETAX_YEARS, 10)


if __name__ == "__main__":
    unittest.main()
