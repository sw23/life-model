# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An error says what to change in the caller's own words: a flag on the command line, an argument in an MCP tool."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from .. import cli
from .. import mcp as server
from ..spec import dumps
from .spec_helpers import minimal, spec_of

#: A flag of the command line (``--actuals``), or an argument as its usage writes it (``FILE``, ``PATH=VALUE``).
_COMMAND_LINE = re.compile(r"(?<!\S)\(?--[a-z]|\bFILE\b|\bPATH\b|\bSPEC\b")


class TestMissingRecords(unittest.TestCase):
    def test_the_server_names_its_arguments(self):
        body = server.reconcile_household(2026, spec=minimal())
        self.assertEqual((body["ok"], body["error"]["kind"]), (False, "validation"))
        self.assertEqual(
            body["error"]["message"],
            "No actual records for 2026: add actuals.2026 to the spec, or pass actuals or actuals_path",
        )

    def test_the_command_line_names_its_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "h.yaml"
            path.write_text(dumps(spec_of(minimal())), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["reconcile", str(path), "--year", "2026"])
        self.assertEqual(code, cli.EXIT_INVALID)
        self.assertIn("add actuals.2026 to the spec, or pass --actuals FILE", err.getvalue())


class TestNoToolNamesAFlag(unittest.TestCase):
    def test_what_each_tool_says_of_bad_input(self):
        spec = minimal()
        for body in (
            server.run_household(),
            server.run_household(example="nobody"),
            server.run_household(spec=spec, years=2, end_year=2027),
            server.run_household(spec=spec, years=0),
            server.run_household(spec=spec, end_year=2020),
            server.run_household(spec=spec, seed=-1),
            server.run_household(spec=spec, scenario="nothing"),
            server.run_household(spec=spec, checks="loud"),
            server.run_household(spec_path="nowhere.yaml"),
            server.compare_change(spec=spec),
            server.compare_change(spec=spec, sets=["people"]),
            server.compare_change(spec=spec, sets=["people[[=1"]),
            server.compare_change(spec=spec, sets=["people[nobody].age=1"]),
            server.compare_change(spec=spec, sets=["meta.name={"]),
            server.compare_change(spec=spec, change={"people": {"nobody": {}}}),
            server.compare_change(spec=spec, sets=["meta.name=x"], montecarlo=-1),
            server.compare_change(spec=spec, sets=["meta.name=x"], montecarlo=server.MAX_TRIALS + 1),
            server.explain_year(1999, spec=spec),
            server.reconcile_household(2026, spec=spec),
            server.reconcile_household(2020, spec=spec),
            server.reconcile_household(2026, spec=spec, actuals={}, actuals_path="x.yaml"),
            server.reconcile_household(2026, spec=spec, actuals_path="nowhere.yaml"),
            server.get_schema("nothing"),
        ):
            with self.subTest(message=body.get("error")):
                self.assertFalse(body["ok"])
                self.assertNotRegex(json.dumps([body["error"], body["findings"]]), _COMMAND_LINE)

    def test_a_fix_that_names_a_command_names_the_tool_too(self):
        spec = minimal()
        spec["meta"]["accepted_warnings"] = ["zzzzzz"]
        (finding,) = server.run_household(spec=spec)["findings"]
        self.assertIn("the tool validate_household", finding["fix"])


if __name__ == "__main__":
    unittest.main()
