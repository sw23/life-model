# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The household spec's schema in parts: an index with a line for each, and one part at a time."""

import json
import unittest

from .. import api
from .. import mcp as server
from ..spec import UnknownSectionError, json_schema, schema_index, schema_section
from ..spec.sections import _Sections
from .test_cli import invoke, invoke_json

SCHEMA = json_schema()
SECTIONS = _Sections()  # (reads the schema once for the many sections below)


def _names() -> list[str]:
    """Every section the index lists."""
    return [
        name if group in ("household", "people", "parts") else f"{group}.{name}"
        for group, lines in SECTIONS.index.items()
        for name in lines
    ]


def _size(value) -> int:
    return len(json.dumps(value))


class TestIndex(unittest.TestCase):
    def test_it_is_short_with_a_line_for_each_section(self):
        index = schema_index()
        self.assertLess(_size(index), 20_000)
        for group, lines in index.items():
            for name, line in lines.items():
                with self.subTest(group=group, name=name):
                    self.assertTrue(line)
                    self.assertNotIn("\n", line)
                    self.assertLessEqual(len(line), 110)

    def test_the_groups(self):
        index = schema_index()
        self.assertEqual(set(index["household"]), set(SCHEMA["properties"]) - {"spec_version"})
        self.assertLessEqual({"accounts", "jobs", "housing", "spending"}, set(index["people"]))
        self.assertNotIn("age", index["people"])  # (a plain field is in the section of its model)
        self.assertLessEqual({"bank", "roth_ira", "401k"}, set(index["accounts"]))
        self.assertLessEqual({"retire", "move", "buy_home"}, set(index["events"]))
        self.assertEqual(index["accounts"]["roth_ira"], "A Roth IRA.")
        self.assertIn("Person", index["parts"])

    def test_every_model_is_in_some_section(self):
        found = set()
        for name in _names():
            section = SECTIONS.section(name)
            found |= {section["schema"].get("title"), *section["schema"].get("$defs", {})}
        self.assertLessEqual(set(SCHEMA["$defs"]), found)


class TestSections(unittest.TestCase):
    def test_every_section_is_small_and_complete(self):
        """A section holds the definitions as the whole schema has them, and says where each of the others is."""
        for name in _names():
            with self.subTest(section=name):
                section = SECTIONS.section(name)
                self.assertEqual(section["section"], name)
                self.assertLess(_size(section), 30_000)
                schema = dict(section["schema"])
                for model, definition in schema.get("$defs", {}).items():
                    self.assertEqual(definition, SCHEMA["$defs"][model])
                for other, line in section["refers_to"].items():
                    self.assertTrue(line)
                    self.assertTrue(SECTIONS.section(other)["schema"])

    def test_references_are_listed(self):
        text = json.dumps(schema_section("Person")["schema"])
        self.assertIn("#/$defs/Spending", text)
        refers_to = schema_section("Person")["refers_to"]
        self.assertIn("Spending", refers_to)
        self.assertIn("accounts", refers_to)  # (one line for all the kinds of account)
        self.assertNotIn("RothIRA", refers_to)

    def test_a_named_model_an_account_kind_and_an_event(self):
        person = schema_section("Person")["schema"]
        self.assertEqual(person, SCHEMA["$defs"]["Person"])
        self.assertEqual(schema_section("accounts.roth_ira")["schema"], SCHEMA["$defs"]["RothIRA"])
        retire = schema_section("events.retire")["schema"]
        self.assertEqual(retire["properties"]["action"]["const"], "retire")
        balance = schema_section("accounts.bank")["schema"]["properties"]["balance"]
        self.assertEqual(balance["x-unit"], "money")
        self.assertTrue(balance["description"])

    def test_a_field_comes_with_the_model_it_holds(self):
        meta = schema_section("meta")["schema"]
        self.assertEqual(meta["$defs"]["Meta"], SCHEMA["$defs"]["Meta"])
        self.assertEqual(set(schema_section("jobs")["schema"]["$defs"]), {"Job", "SelfEmployment"})

    def test_a_field_of_many_kinds_lists_them(self):
        events = schema_section("events")
        self.assertNotIn("$defs", events["schema"])
        self.assertEqual(events["refers_to"]["events.retire"], schema_index()["events"]["retire"])

    def test_other_spellings(self):
        for spelling, name in (
            ("retire", "events.retire"),
            ("rrsp", "accounts.rrsp"),
            ("people.accounts", "accounts"),
            ("people[0].accounts[2]", "accounts"),
            ("household.meta", "meta"),
            ("household.people", "people"),
            ("household.people[0].accounts", "accounts"),
            ("household.events.retire", "events.retire"),
            ("parts.Mortgage", "Mortgage"),
            ("rothira", "RothIRA"),
            ("Home", "Home"),
            ("mortgage", "Mortgage"),
        ):
            with self.subTest(spelling=spelling):
                self.assertEqual(schema_section(spelling), schema_section(name))

    def test_every_name_of_the_index_with_its_group(self):
        """An index is read as ``{group: {name: line}}``, so ``group.name`` names each section of it."""
        for group, lines in SECTIONS.index.items():
            for name in lines:
                with self.subTest(section=f"{group}.{name}"):
                    self.assertIn(SECTIONS.find(f"{group}.{name}"), (name, f"{group}.{name}"))

    def test_unknown_and_ambiguous_names(self):
        with self.assertRaises(UnknownSectionError) as caught:
            schema_section("acounts")
        self.assertIn("accounts", str(caught.exception))
        with self.assertRaises(UnknownSectionError) as caught:
            schema_section("disability")
        self.assertIn("events.disability", str(caught.exception))
        self.assertIn("insurance.disability", str(caught.exception))


class TestTools(unittest.TestCase):
    def test_mcp_get_schema(self):
        index = server.get_schema()
        self.assertTrue(index["ok"])
        self.assertEqual(index["sections"], schema_index())
        self.assertLess(_size(index), 20_000)
        self.assertEqual(server.get_schema("events.retire")["schema"], schema_section("events.retire")["schema"])
        self.assertEqual(server.get_schema("all")["schema"], SCHEMA)
        unknown = server.get_schema("no_such_part")
        self.assertEqual((unknown["ok"], unknown["error"]["kind"]), (False, "validation"))

    def test_command(self):
        code, whole = invoke_json("schema")
        self.assertEqual((code, whole["schema"]), (0, SCHEMA))
        self.assertEqual(invoke_json("schema", "all")[1]["schema"], SCHEMA)
        code, index = invoke_json("schema", "--index")
        self.assertEqual((code, index["sections"]), (0, schema_index()))
        code, section = invoke_json("schema", "accounts.bank")
        self.assertEqual((code, section["section"]), (0, "accounts.bank"))
        code, out, _ = invoke("schema", "accounts.bank")
        self.assertEqual((code, json.loads(out)), (0, schema_section("accounts.bank")))
        code, out, _ = invoke("schema", "--index")
        self.assertIn("roth_ira: A Roth IRA.", out)
        self.assertEqual(invoke("schema", "no_such_part")[0], 2)
        self.assertEqual(invoke("schema", "meta", "--index")[0], 2)

    def test_python(self):
        self.assertEqual(api.schema(), {"schema": SCHEMA})
        with self.assertRaises(api.InputError):
            api.schema("no_such_part")


if __name__ == "__main__":
    unittest.main()
