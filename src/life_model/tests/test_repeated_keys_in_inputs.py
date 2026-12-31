# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A change, a file of actual records and a ``--set`` value that give a key twice are refused: the parsers would keep the
last value and lose the others."""

import json
import unittest

from .. import api
from .test_cli import CliTestCase, invoke_json

CHANGE = "people:\n  sam: {retirement_age: 60}\npeople:\n  sam: {age: 40}\n"
RECORDS = "2026:\n  documents:\n    - {form: W-2, box1: 1, box1: 2}\n"


class TestRepeatedKeys(CliTestCase):
    def _file(self, name: str, text: str):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_change_file(self):
        as_json = '{"meta": {"name": "A"},\n "meta": {"end_year": 2030}}'
        for name, text, key, lines in (
            ("change.yaml", CHANGE, "people", (1, 3)),
            ("change.json", as_json, "meta", (1, 2)),
        ):
            with self.subTest(name), self.assertRaises(api.InputError) as caught:
                api.load_change(self._file(name, text))
            message = str(caught.exception)
            for part in (name, repr(key), f"line {lines[0]}", f"line {lines[1]}"):
                self.assertIn(part, message)

    def test_a_records_file_and_records_as_text(self):
        for source in (self._file("records.yaml", RECORDS), RECORDS):
            with self.subTest(type(source).__name__), self.assertRaises(api.InputError) as caught:
                api.load_actuals(source)
            self.assertIn("'box1'", str(caught.exception))

    def test_an_assignment(self):
        with self.assertRaises(api.InputError) as caught:
            api.parse_assignment("people[sam].spending={amount_annual: 1, amount_annual: 2}")
        self.assertIn("'amount_annual'", str(caught.exception))
        self.assertEqual(api.parse_assignment("a.b={x: 1, y: [2]}"), ("a.b", {"x": 1, "y": [2]}))
        self.assertEqual(api.parse_assignment("a="), ("a", ""))
        self.assertEqual(api.parse_assignment("a=null"), ("a", None))

    def test_the_command_exits_2(self):
        change = self._file("change.yaml", CHANGE)
        code, payload = invoke_json("compare", "--example", "single_renter", "--change", str(change))
        self.assertEqual((code, payload["error"]["kind"]), (2, "validation"))
        self.assertIn("given twice", payload["error"]["message"])

    def test_what_is_read_as_before(self):
        change = {"people": {"sam": {"retirement_age": 60}}, "events+": []}
        self.assertEqual(api.load_change(self._file("c.json", json.dumps(change, indent="\t"))), change)
        self.assertEqual(api.load_change(self._file("empty.yaml", "# nothing\n")), {})
        merged = "base: &b {a: 1, c: 3}\nother:\n  <<: *b\n  a: 2\n"  # (a key beside the merge that replaces it)
        self.assertEqual(api.load_change(self._file("m.yaml", merged))["other"], {"a": 2, "c": 3})
        for text in ('{"2026": {"wages": 1}}', "{2026: {wages: 1}}"):
            with self.subTest(text), self.assertRaises(ValueError) as caught:  # read, and refused for its field
                api.load_actuals(text)
            self.assertIn("wages", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
