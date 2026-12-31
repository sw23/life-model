# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An entry of ``meta.accepted_warnings`` whose code no warning has any more, for the whole household (``code``) or for one place
(``code@path``), is migrated."""

import unittest

from ..spec.migrate import migrate_data, migrate_text, outdated
from ..spec.validate import validate_spec
from .spec_helpers import minimal

RETIRED = "municipal_tax_not_in_closing_cash"


def _accepting(*entries: str) -> dict:
    data = {"spec_version": 2, **minimal()}
    data["meta"]["accepted_warnings"] = list(entries)
    return data


class TestRetiredWarningCodes(unittest.TestCase):
    def test_a_code_of_a_development_version(self):
        for entry in (RETIRED, f"{RETIRED}@events[0]"):
            with self.subTest(entry):
                old = _accepting("zero_growth", entry)
                self.assertIn("life-model migrate", outdated(old) or "")
                self.assertEqual([f.code for f in validate_spec(old)], ["schema.outdated_spec"])
                migrated, changes = migrate_data(old)
                self.assertEqual(migrated, _accepting("zero_growth"))
                said = [str(change) for change in changes]
                self.assertEqual(said, [f"meta.accepted_warnings ({entry}) -> dropped: no warning has this code"])
                self.assertEqual([f for f in validate_spec(migrated) if f.level == "error"], [])

    def test_a_renamed_code_keeps_its_place(self):
        migrated, changes = migrate_data(_accepting("warning@events[0].at", "warning"))
        self.assertEqual(migrated, _accepting("event_after_end@events[0].at", "event_after_end"))
        self.assertEqual(changes[0].new, "meta.accepted_warnings (event_after_end@events[0].at)")

    def test_the_text(self):
        text = f"spec_version: 2\nmeta:\n  accepted_warnings: [zero_growth, {RETIRED}]  # kept\npeople:\n  - id: alex\n"
        self.assertEqual(migrate_text(text).text, text.replace(f", {RETIRED}", ""))

    def test_a_code_that_never_was_is_an_error(self):
        self.assertIsNone(outdated(_accepting("municipal_tax")))
        found = [f.code for f in validate_spec(_accepting("municipal_tax")) if f.level == "error"]
        self.assertEqual(found, ["unknown_warning_code"])


if __name__ == "__main__":
    unittest.main()
