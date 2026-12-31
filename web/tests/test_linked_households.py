# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The form's edits leave nothing that names what they removed (needs Node 22.18 or later)."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

from life_model import api
from life_model.spec.schema import Identifier, json_schema

sys.path.append(str(Path(__file__).parent))
from test_form_edits import edited_households

HOUSEHOLDS = Path(__file__).with_name("linked_households.mjs")
IDENTIFIER = Identifier.__metadata__[0].metadata
PATTERN = next(rule.pattern for rule in IDENTIFIER if hasattr(rule, "pattern"))


def linked_households() -> dict:
    script = f"import('{HOUSEHOLDS.as_uri()}').then(({{linked}}) => console.log(JSON.stringify(linked)))"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


def fields_with_an_id(schema: Any, field: str = "", found: set | None = None) -> set:
    """The fields that hold ids, or a list or a mapping of them."""
    found = set() if found is None else found
    if isinstance(schema, list):
        for item in schema:
            fields_with_an_id(item, field, found)
    elif isinstance(schema, dict):
        if schema.get("pattern") == PATTERN or PATTERN in schema.get("patternProperties", {}):
            found.add(field)
        for name, item in schema.items():
            if name in ("properties", "$defs"):
                for key, value in item.items():
                    fields_with_an_id(value, key, found)
            else:
                fields_with_an_id(item, field, found)
    return found


def fields_naming(value: Any, ids: set, field: str = "", found: set | None = None) -> set:
    """The fields of a household that hold one of ``ids``, or a list or a mapping of them, other than as an own id."""
    found = set() if found is None else found
    if isinstance(value, str) and value in ids and field != "id":
        found.add(field)
    elif isinstance(value, list):
        for item in value:
            fields_naming(item, ids, field, found)
    elif isinstance(value, dict):
        if ids & value.keys():
            found.add(field)
        for name, item in value.items():
            fields_naming(item, ids, name, found)
    return found


def ids_in(value: Any) -> set:
    items = value if isinstance(value, list) else value.values() if isinstance(value, dict) else ()
    own = {value["id"]} if isinstance(value, dict) and "id" in value else set()
    return own.union(*(ids_in(item) for item in items))


class TestLinkedHouseholds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.households = linked_households()

    def test_they_are_valid(self):
        for name, household in self.households.items():
            with self.subTest(name):
                self.assertEqual([f"{f.path}: {f.message}" for f in api.validate(household) if f.level == "error"], [])

    def test_they_have_every_field_that_can_name_something(self):
        # For a new field, use it in linked_households.mjs, and see that the edits still leave a valid household.
        used = set().union(*(fields_naming(household, ids_in(household)) for household in self.households.values()))
        self.assertEqual(fields_with_an_id(json_schema()) - used - {"id", "program"}, set())

    def test_what_is_left_after_a_removal_runs(self):
        edits = {name: household for name, household in edited_households().items() if name.startswith("linked")}
        removals = ("remove", "divorce", "move to CA")
        left = {name: household for name, household in edits.items() if name.partition(": ")[2].endswith(removals)}
        self.assertGreaterEqual(len(left), 8)
        for name, household in left.items():
            with self.subTest(name):
                household["meta"]["end_year"] = household["meta"]["start_year"] + 5
                self.assertEqual(api.summarize(api.run(household, seed=1))["conservation_failures"], [])


if __name__ == "__main__":
    unittest.main()
