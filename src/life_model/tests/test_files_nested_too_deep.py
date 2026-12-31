# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household, a change or actual records nested deeper than any real one are invalid input, not a crash."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import life_model

from .. import api, cli
from .. import mcp as server
from ..spec import HouseholdSpec, SpecValidationError, dumps, validate_spec
from ..spec.migrate import MigrationError, migrate_text
from ..spec.text import MAX_NESTING, NestedTooDeepError, read_text
from .spec_helpers import minimal, spec_of

#: The parsers stop at some of these depths, and read the others.
DEPTHS = (MAX_NESTING + 1, 400, 900, 20000)
SAID = "nested too deep"


def _yaml(depth: int, head: str = "spec_version: 2\nmeta: ") -> str:
    return head + "[" * (depth - 1) + "]" * (depth - 1) + "\n"


def _json(depth: int) -> str:
    return '{"meta": ' + "[" * (depth - 1) + "]" * (depth - 1) + "}"


def _deep(depth: int = 3000) -> dict:
    data: dict = {}
    for _ in range(depth):
        data = {"meta": data}
    return data


class TestTheReader(unittest.TestCase):
    def test_a_text_past_the_limit_is_refused(self):
        for depth in DEPTHS:
            for fmt, text in (("yaml", _yaml(depth)), ("yaml", _json(depth)), ("json", _json(depth))):
                with self.subTest(depth=depth, fmt=fmt), self.assertRaisesRegex(NestedTooDeepError, SAID):
                    read_text(text, fmt)

    def test_a_text_at_the_limit_is_read(self):
        self.assertEqual(read_text(_yaml(MAX_NESTING), "yaml")["spec_version"], 2)
        self.assertIn("meta", read_text(_json(MAX_NESTING), "json"))

    def test_anchors_that_add_up_are_refused(self):
        rows = [f"k{i}: &k{i} {'[' * 50}{f'*k{i - 1}' if i else 1}{']' * 50}" for i in range(4)]
        with self.assertRaises(NestedTooDeepError):
            read_text("\n".join(rows), "yaml")

    def test_a_mapping_that_holds_itself_is_refused(self):
        with self.assertRaises(NestedTooDeepError):
            read_text("&a\nmeta: *a\n", "yaml")

    def test_a_value_shared_many_times_is_read_quickly(self):
        rows = ["k0: &k0 [1]"] + [f"k{i}: &k{i} [{', '.join([f'*k{i - 1}'] * 9)}]" for i in range(1, 30)]
        self.assertEqual(len(read_text("\n".join(rows), "yaml")), 30)


class _Files(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.good = self.file("good.yaml", dumps(spec_of(minimal())))

    def file(self, name: str, text: str) -> str:
        path = self.directory / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def deep_files(self) -> list[str]:
        return [self.file("d.yaml", _yaml(900)), self.file("d.json", _json(3000))]


class TestTheCommandLine(_Files):
    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_every_command_that_reads_a_file(self):
        for path in self.deep_files():
            for argv in (
                ("validate", path),
                ("run", path),
                ("compare", self.good, "--change", path),
                ("reconcile", self.good, "--year", "2026", "--actuals", path),
                ("migrate", path),
            ):
                with self.subTest(command=argv[0], file=Path(path).name):
                    code, out, err = self.run_cli(*argv)
                    self.assertEqual(code, cli.EXIT_INVALID, err)
                    self.assertIn(SAID, out + err)
                    code, out, _ = self.run_cli(*argv, "--json")
                    document = json.loads(out)
                    self.assertEqual((code, document["ok"]), (cli.EXIT_INVALID, False))
                    self.assertEqual(document["error"]["kind"], "validation")
                    self.assertIn(SAID, out)

    def test_a_value_on_the_command_line(self):
        code, _, err = self.run_cli("compare", self.good, "--set", "events=" + "[" * 900 + "]" * 900)
        self.assertEqual(code, cli.EXIT_INVALID)
        self.assertIn(SAID, err)


class TestPython(_Files):
    def test_validate_gives_a_finding(self):
        for source in (*self.deep_files(), _yaml(900), _json(3000), _deep()):
            (finding,) = life_model.validate(source)
            self.assertEqual((finding.level, finding.path, finding.code), ("error", "(root)", "unreadable"))
            self.assertIn(SAID, finding.message)

    def test_run_raises_it(self):
        for source in (_yaml(900), _deep()):
            with self.assertRaises(SpecValidationError) as raised:
                life_model.run(source)
            self.assertIn(SAID, str(raised.exception))

    def test_validate_spec_gives_a_finding(self):
        for source in (_deep(), _json(150), _json(20000)):
            (finding,) = validate_spec(source)
            self.assertEqual(finding.code, "unreadable")

    def test_a_change_or_records_given_as_data(self):
        spec: HouseholdSpec = spec_of(minimal())
        with self.assertRaisesRegex(api.InputError, SAID):
            api.apply_change(spec, _deep())
        with self.assertRaisesRegex(api.InputError, SAID):
            api.apply_change(spec, sets=[("meta", _deep())])
        with self.assertRaisesRegex(api.InputError, SAID):
            api.load_actuals({2026: _deep()})

    def test_a_file_is_not_migrated(self):
        with self.assertRaisesRegex(MigrationError, SAID):
            migrate_text(_yaml(900))


class TestTheServer(_Files):
    def failed(self, body: dict) -> None:
        self.assertEqual((body["ok"], body["error"]["kind"]), (False, "validation"))
        self.assertIn(SAID, json.dumps(body))
        if importlib.util.find_spec("mcp") is not None:
            self.assertTrue(server._answer(body).model_dump(by_alias=True)["isError"])

    def test_every_tool_that_reads_a_household(self):
        for source in ({"spec": _yaml(900)}, {"spec": _deep()}, {"spec_path": self.file("d.yaml", _yaml(900))}):
            self.failed(server.run_household(**source))
            self.failed(server.compare_change(**source, sets=["meta.name=x"]))
            self.failed(server.explain_year(2026, **source))
            self.failed(server.reconcile_household(2026, **source))
            body = server.validate_household(**source)
            self.assertEqual((body["valid"], len(body["findings"])), (False, 1))

    def test_a_change_and_records(self):
        self.failed(server.compare_change(spec_path=self.good, change=_deep()))
        self.failed(server.compare_change(spec_path=self.good, sets=["events=" + "[" * 900 + "]" * 900]))
        self.failed(server.reconcile_household(2026, spec_path=self.good, actuals=_deep()))
        path = self.file("actuals.yaml", _yaml(900))
        self.failed(server.reconcile_household(2026, spec_path=self.good, actuals_path=path))


if __name__ == "__main__":
    unittest.main()
