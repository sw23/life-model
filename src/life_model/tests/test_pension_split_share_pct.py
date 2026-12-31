# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The Canadian ``pension_split`` election says in ``share_pct`` what percent of the pension is split. Earlier files of format 2
call it ``share``, and format 1 had it on the person."""

import copy
import unittest
from pathlib import Path

import yaml

from .. import api
from ..spec import SpecValidationError, build_model, spec_from_model, to_data
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from ..spec.validate import validate_spec
from .spec_helpers import spec_of

SPEC = Path(__file__).parent / "goldens" / "households" / "ca_pension_split_2026" / "spec.yaml"


def _household(value: object, name: str = "share_pct") -> dict:
    data = {**yaml.safe_load(SPEC.read_text()), "spec_version": 2}
    data["tax_elections"] = [{"election": "pension_split", "person": "pat", name: value}]
    return data


def _format_1(value: object) -> dict:
    data = {**_household(value), "spec_version": 1}
    del data["tax_elections"]
    data["people"][0]["canada"] = {"pension_split": value}
    return data


class TestPensionSplitSharePct(unittest.TestCase):
    def test_a_percent_or_a_word(self):
        for value in (40, "auto", "none"):
            with self.subTest(value):
                self.assertEqual([f for f in validate_spec(_household(value)) if f.level == "error"], [])
                spec = spec_of(_household(value))
                self.assertEqual(spec.tax_elections[0].share_pct, value)
                pat = next(p for p in build_model(spec).agents if getattr(p, "spec_id", None) == "pat")
                self.assertEqual(pat.profile("CA").election("pension_split", 2026, "auto"), value)
                written = to_data(spec_from_model(build_model(spec)))["tax_elections"]
                self.assertEqual(written, _household(value)["tax_elections"])
        for value in (51, "all"):
            with self.subTest(value):
                self.assertTrue([f for f in validate_spec(_household(value)) if f.level == "error"])

    def test_a_fraction_gets_the_warning_of_a_percent(self):
        found = [(f.code, f.path) for f in validate_spec(_household(0.4))]
        self.assertIn(("fraction_percent", "tax_elections[0].share_pct"), found)

    def test_earlier_files(self):
        for value in (40, "auto", "none"):
            new = _household(value)
            now = api.run(copy.deepcopy(new), seed=1).model_frame
            for name, old in {"format 1": _format_1(value), "format 2": _household(value, "share")}.items():
                with self.subTest(value, file=name):
                    migrated, changes = migrate_data(old)
                    self.assertEqual(migrated, new)
                    self.assertTrue(changes)
                    self.assertTrue(api.run(migrated, seed=1).model_frame.equals(now))
        _, changes = migrate_data(_household(40, "share"))
        self.assertEqual([str(change) for change in changes], ["tax_elections[0].share -> tax_elections[0].share_pct"])

    def test_the_text(self):
        old = "# Theirs.\ntax_elections:\n  - {election: pension_split, person: pat, share: 40}  # agreed\npeople:\n  - id: pat\n"
        migrated = migrate_text(old)
        self.assertTrue(migrated.comments_kept)
        self.assertEqual(migrated.text, old.replace("share: 40", "share_pct: 40"))
        old = "spec_version: 1\npeople:\n  - id: pat\n    canada:\n      pension_split: 40  # agreed\n"
        migrated = migrate_text(old)
        self.assertTrue(migrated.comments_kept)
        self.assertIn("  - {election: pension_split, person: pat, share_pct: 40}  # agreed", migrated.text)

    def test_a_file_that_is_not_migrated(self):
        old = _household(40, "share")
        self.assertIn("life-model migrate", outdated(old))
        with self.assertRaisesRegex(SpecValidationError, "life-model migrate"):
            api.run(old)
        old["tax_elections"][0]["share_pct"] = 40
        with self.assertRaisesRegex(MigrationError, "keep one"):
            migrate_data(old)


if __name__ == "__main__":
    unittest.main()
