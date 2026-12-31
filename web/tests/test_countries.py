# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the web app's form says about each country is what the country's pack says (needs Node 22.18 or later)."""

import json
import subprocess
import unittest
from pathlib import Path
from typing import get_args

from life_model.countries import default_country, get_country

FORMS = Path(__file__).resolve().parents[1] / "src" / "household" / "countries" / "index.ts"
PRINT = "const { COUNTRIES, DEFAULT_COUNTRY } = await import(process.argv[1]); console.log(JSON.stringify([COUNTRIES, DEFAULT_COUNTRY]))"


def literals(models, field: str) -> set[str]:
    """The values that `field` can have in any of `models`."""
    return {value for model in models for value in get_args(model.model_fields[field].annotation)}


class TestCountries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        command = ["node", "--input-type=module", "-e", PRINT, FORMS.as_uri()]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise RuntimeError(done.stderr)
        cls.forms, cls.default = json.loads(done.stdout)

    def test_the_default_country_is_the_simulators(self):
        self.assertEqual(self.default, default_country())

    def test_each_form_matches_its_pack(self):
        for code, form in self.forms.items():
            pack = get_country(code)
            fragment = pack.spec_fragment()
            blocks = {fragment.block_field} - {None}
            with self.subTest(code):
                self.assertTrue(pack.simulated)
                self.assertEqual(form["name"], pack.name)
                self.assertEqual(form["currency"]["code"], pack.currency.code)
                self.assertEqual(form["region"]["field"], pack.region_field)
                self.assertEqual(
                    set(form["accounts"]), literals(fragment.accounts, "kind") | set(fragment.account_kinds)
                )
                self.assertEqual(set(form["events"]), literals(fragment.events, "action"))
                self.assertEqual(set(form["pensions"]), {pension.program for pension in pack.public_pensions})
                self.assertLessEqual(blocks, set(form["fields"]))
                # What its rules read and not every country's do. (The region and the elections go with every move.)
                named = {one.path.rpartition(".")[2]: one for one in fragment.fields if not one.values}
                within = {"state", "default_state", "medicare", "medicaid"}
                self.assertLessEqual(set(named) - within, set(form["fields"]))
                values = {one.path.rpartition(".")[2]: set(one.values) for one in fragment.fields if one.values}
                values.pop("election", None)
                self.assertEqual({field: set(known) for field, known in form["values"].items()}, values)


if __name__ == "__main__":
    unittest.main()
