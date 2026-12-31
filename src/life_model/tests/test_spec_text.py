# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Reading the text of a spec file: a key given twice, and a format this version does not read."""

import copy
import json
import unittest

import yaml

from .. import api
from ..spec import SpecValidationError, dumps, loads, validate_spec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from ..spec.text import DuplicateKeyError, read_text
from ..spec.validate import duplicate_key
from .spec_helpers import minimal, spec_of

TWICE = """\
meta: {name: x, start_year: 2026}
people:
  - id: alex
    name: Alex
    age: 40
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts:
      - {kind: brokerage, balance: 999999}
    jobs: []
    accounts:
      - {kind: bank, balance: 100}
"""


class TestAKeyGivenTwice(unittest.TestCase):
    def _error(self, text: str, fmt: str = "yaml") -> DuplicateKeyError:
        with self.assertRaises(DuplicateKeyError) as caught:
            read_text(text, fmt)
        return caught.exception

    def test_yaml_names_the_key_and_both_lines(self):
        error = self._error(TWICE)
        self.assertEqual((error.path, error.first, error.second), ("people[0].accounts", 8, 11))
        self.assertIn("'accounts' is given twice", str(error))
        self.assertIn("line 8", str(error))
        self.assertIn("line 11", str(error))

    def test_json_does_too(self):
        text = (
            '{\n "meta": {"name": "a \\" {b", "x": [1, {"y": "z"}]},\n "people": [\n  {},\n  {"id": 1,\n   "id": 2}]}'
        )
        error = self._error(text, "json")
        self.assertEqual((error.path, error.first, error.second), ("people[1].id", 5, 6))

    def test_a_flow_mapping_is_checked(self):
        self.assertEqual(self._error("a: {b: 1, b: 2}").path, "a.b")

    def test_equal_keys_of_two_mappings_are_not_twice(self):
        for fmt, text in (("yaml", "a: [{b: 1}, {b: 1}]\nb: 2"), ("json", '{"a": [{"b": 1}, {"b": "b"}], "b": 2}')):
            with self.subTest(fmt=fmt):
                self.assertEqual(set(read_text(text, fmt)), {"a", "b"})

    def test_a_key_that_replaces_a_merged_one_is_not_twice(self):
        text = "x: {y: &a {k: 1, m: 1}}\nz: {q: {w: &b {<<: *a, k: 2}}}\nv: {<<: *b, k: 3}\n"
        self.assertEqual(read_text(text, "yaml")["v"], {"k": 3, "m": 1})

    def test_a_merge_key_given_twice(self):
        """The parser reads only the last ``<<``. One with a list brings in both."""
        error = self._error("a: {b: 1,\n <<: {x: 1},\n <<: {y: 2}}")
        self.assertEqual((error.path, error.first, error.second), ("a.<<", 2, 3))
        self.assertIn("<<: [*a, *b]", duplicate_key(error).fix or "")
        self.assertEqual(read_text("a: {<<: [{x: 1}, {y: 2}]}", "yaml"), {"a": {"x": 1, "y": 2}})

    def test_keys_that_read_as_one_value(self):
        for text in ("{1: a, 1.0: b}", "{yes: a, true: b}", "{1: a, 0x1: b}"):
            with self.subTest(text=text):
                self._error(text)
        self.assertEqual(read_text("{1: a, '1': b}", "yaml"), {1: "a", "1": "b"})

    def test_it_reads_what_the_libraries_read(self):
        data = {**minimal(), "events": [{"action": "retire", "person": "alex", "at": {"year": 2027}}]}
        for fmt, text in (("yaml", yaml.safe_dump(data)), ("json", json.dumps(data, indent=2))):
            self.assertEqual(read_text(text, fmt), data)
        self.assertIsNone(read_text("", "yaml"))

    def test_a_spec_is_not_loaded(self):
        as_json = json.dumps(minimal()).replace('"people"', '"meta": {"name": "y", "start_year": 2026}, "people"')
        for text, path in ((TWICE, "people[0].accounts"), (as_json, "meta")):
            with self.subTest(path=path):
                with self.assertRaises(SpecValidationError) as caught:
                    loads(text)
                (finding,) = caught.exception.findings
                self.assertEqual((finding.code, finding.path), ("duplicate_key", path))
                self.assertEqual(api.validate(text if "\n" in text else text + "\n"), [finding])
        self.assertEqual([f.code for f in validate_spec(as_json)], ["duplicate_key"])

    def test_a_file_is_not_migrated(self):
        for text in (TWICE, "spec_version: 1\n" + TWICE):
            with self.assertRaisesRegex(MigrationError, "'accounts' is given twice.*line"):
                migrate_text(text)

    def test_a_dumped_spec_loads(self):
        spec = spec_of(minimal())
        for fmt in ("yaml", "json"):
            self.assertEqual(loads(dumps(spec, fmt)), spec)


class TestTheFormat(unittest.TestCase):
    def test_a_newer_format_says_to_upgrade(self):
        data = {**minimal(), "spec_version": 3, "novelty": 1}
        (finding,) = validate_spec(data)
        self.assertEqual(finding.code, "schema.newer_spec")
        self.assertRegex(finding.message, "format 3.*newer version of life-model.*[Uu]pgrade")
        with self.assertRaisesRegex(MigrationError, "newer version of life-model.*upgrade"):
            migrate_data(data)
        self.assertIsNone(outdated(data))  # nothing to migrate

    def test_an_old_file_without_a_version_says_to_migrate(self):
        cases = {}
        for name, value in (
            ("social_security", {"claim_age": 67}),
            ("us", {}),
            ("state", "CA"),
            ("widowed_year", 2020),
        ):
            data = copy.deepcopy(minimal())
            data["people"][0][name] = value
            cases[name] = data
        for name, data in cases.items():
            with self.subTest(name=name):
                (finding,) = validate_spec(data)
                self.assertEqual(finding.code, "schema.outdated_spec")
                self.assertIn("life-model migrate", finding.message)


if __name__ == "__main__":
    unittest.main()
