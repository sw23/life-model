# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Bad input of the command line and of the one-call functions: exit code 2, ``validation`` and one line that says what
is wrong, before anything runs."""

import os
import sys
import unittest
from unittest import mock

import yaml

from .. import api
from ..spec import SpecValidationError
from ..tools import UnsupportedJurisdictionError
from .ontario_households import ontario, two_currencies
from .test_cli import CliTestCase, invoke, invoke_json

#: The second line is not YAML; the first holds something an error message must not repeat.
MALFORMED = "secret_key: SK-1234\nmeta: {name: [unclosed\npeople: : x\n"


class ErrorTestCase(CliTestCase):
    def assert_invalid(self, *argv: str, says: str) -> dict:
        """The command exits 2 with ``validation``, and ``says`` is in its one-line message (or its only finding)."""
        code, payload = invoke_json(*argv)
        self.assertEqual(code, 2, payload)
        self.assertEqual(payload["error"]["kind"], "validation")
        findings = payload["error"]["findings"]
        message = findings[0]["message"] if findings else payload["error"]["message"]
        self.assertIn(says, message)
        self.assertNotIn("\n", message)
        text_code, _, err = invoke(*argv)
        self.assertEqual(text_code, 2)
        self.assertNotIn("Traceback", err)
        return payload


class TestUnreadableFiles(ErrorTestCase):
    def setUp(self):
        super().setUp()
        self.bad = {}
        for name, text in (("yaml", MALFORMED), ("json", '{"meta": {"name": }')):
            self.bad[name] = str(self.tmp / f"bad.{name}")
            (self.tmp / f"bad.{name}").write_text(text)

    def test_a_spec(self):
        for kind, path in self.bad.items():
            for command in (["run"], ["validate"], ["explain", "--year", "2026"], ["montecarlo"]):
                with self.subTest(kind=kind, command=command[0]):
                    payload = self.assert_invalid(*command, path, says=f"not valid {kind.upper()}")
                    self.assertNotIn("SK-1234", str(payload))

    def test_the_message_says_where(self):
        findings = api.validate(self.bad["yaml"])
        self.assertEqual([(f.level, f.code) for f in findings], [("error", "unreadable")])
        self.assertRegex(findings[0].message, r"line \d, column \d+")
        with self.assertRaises(SpecValidationError):
            api.load_spec(MALFORMED)

    def test_a_change_file(self):
        for path in self.bad.values():
            self.assert_invalid("compare", str(self.spec_path), "--change", path, says="not valid")

    def test_an_actuals_file(self):
        self.assert_invalid(
            "reconcile", str(self.spec_path), "--year", "2026", "--actuals", self.bad["yaml"], says="not valid YAML"
        )

    def test_files_that_are_not_text(self):
        path = self.tmp / "h.yaml"
        path.write_bytes(b"\xff\xfe\x00\x81")
        self.assert_invalid("run", str(path), says="not valid")
        self.assert_invalid("compare", "--example", "single_renter", "--change", str(path), says="not valid")

    def test_a_value_of_set(self):
        self.assert_invalid("compare", str(self.spec_path), "--set", "meta.name=[a", says="Cannot read the value")


class TestRunOverrides(ErrorTestCase):
    def test_years_out_of_range(self):
        spec = str(self.spec_path)
        for command in ("run", "montecarlo"):
            self.assert_invalid(command, spec, "--years", "2000", says="less than or equal to")
            self.assert_invalid(command, spec, "--end-year", "9999", says="less than or equal to")
            self.assert_invalid(command, spec, "--end-year", "2000", says="before the first year, 2026")
        self.assert_invalid("run", spec, "--end-year", "2000", "--checks", "off", says="before the first year, 2026")

    def test_a_spec_that_ends_before_it_starts_without_checks(self):
        data = self.spec_data()
        data["meta"]["end_year"] = 2000
        spec = str(self.write_spec(data))
        self.assert_invalid("run", spec, "--checks", "off", says="before the first year, 2026")

    def test_seeds_trials_and_workers(self):
        spec = str(self.spec_path)
        for command in (["run"], ["montecarlo"], ["compare", "--set", "meta.name=x"]):
            self.assert_invalid(command[0], spec, *command[1:], "--seed", "-1", says="seed")
        change = ("compare", spec, "--set", "meta.name=x")
        self.assert_invalid(*change, "--montecarlo", "-1", says="montecarlo")
        self.assert_invalid(*change, "--montecarlo", "2", "--workers", "0", says="workers")
        self.assert_invalid("montecarlo", spec, "--n", "2", "--workers", "0", says="workers")

    def test_nothing_runs(self):
        with mock.patch("life_model.api.build") as build:
            invoke("compare", str(self.spec_path), "--set", "meta.name=x", "--montecarlo", "-1")
        build.assert_not_called()


class TestOutputs(ErrorTestCase):
    def assert_refused_before_running(self, out: str, says: str) -> None:
        with mock.patch("life_model.api.build") as build:
            for command in (["run"], ["run", "--format", "csv"], ["montecarlo", "--n", "2"]):
                self.assert_invalid(*command, str(self.spec_path), "--out", out, says=says)
        build.assert_not_called()

    def test_out_is_a_file(self):
        (self.tmp / "taken").write_text("x")
        self.assert_refused_before_running(str(self.tmp / "taken"), "is a file")
        self.assert_refused_before_running(str(self.tmp / "taken" / "below"), "is a file")

    @unittest.skipIf(sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs permissions")
    def test_out_cannot_be_written(self):
        locked = self.tmp / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        try:
            self.assert_refused_before_running(str(locked), "Cannot write")
            self.assert_refused_before_running(str(locked / "new" / "deep"), "Cannot write")
        finally:
            locked.chmod(0o700)

    def test_wrote_lists_this_runs_files(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "notes.json").write_text("{}")
        (out / "old.csv").write_text("a")
        spec = str(self.spec_path)
        for argv in (
            ["run", spec, "--years", "1", "--format", "csv", "--collect", "month"],
            ["montecarlo", spec, "--n", "1", "--years", "1", "--workers", "1", "--format", "csv"],
        ):
            _, payload = invoke_json(*argv, "--out", str(out))
            names = [os.path.basename(path) for path in payload["files"]]
            self.assertEqual(names, sorted(names))
            self.assertNotIn("notes.json", names)
            self.assertNotIn("old.csv", names)
            self.assertTrue({"model.csv", "events.csv", "meta.json"} <= set(names))
            self.assertTrue(all(os.path.exists(path) for path in payload["files"]))
            self.assertEqual("monthly.csv" in names, argv[0] == "run")

    def test_migrate_a_directory(self):
        self.assert_invalid("migrate", str(self.tmp), says="is a directory")

    def test_migrate_an_unreadable_file_says_where(self):
        for name, content, says in (
            ("bad.yaml", MALFORMED.encode(), r"bad\.yaml: not valid YAML: line 3, column \d+: "),
            ("bad.json", b'{"secret_key": "SK-1234", "meta": }', r"bad\.json: not valid JSON: line 1, column \d+: "),
            ("bytes.yaml", b"\xff\xfe\x00\x81", "it is not UTF-8 text"),
        ):
            with self.subTest(name=name):
                (self.tmp / name).write_bytes(content)
                payload = self.assert_invalid("migrate", str(self.tmp / name), says="not valid")
                self.assertRegex(payload["error"]["message"], says)
                for quoted in ("SK-1234", "unclosed", "^"):
                    self.assertNotIn(quoted, payload["error"]["message"])


class TestReconcileElsewhere(ErrorTestCase):
    def test_the_country_is_checked_before_the_records(self):
        for spec in (ontario(), two_currencies(default_country="US")):
            path = str(self.write_spec(spec))
            for more in ([], ["--actuals", str(self.tmp / "none.yaml")]):
                self.assert_invalid("reconcile", path, "--year", "2026", *more, says="this one involves CA")
        with self.assertRaises(UnsupportedJurisdictionError):
            api.reconcile(ontario(), 2026)


class TestSeveralChangeFiles(CliTestCase):
    def _compare(self, *patches: dict, **more):
        files = []
        for index, patch in enumerate(patches):
            files.append(self.tmp / f"change{index}.yaml")
            files[-1].write_text(yaml.safe_dump(patch))
        args = [part for path in files for part in ("--change", str(path))]
        with mock.patch("life_model.api.run", wraps=api.run) as run:
            code, payload = invoke_json("compare", str(self.spec_path), *args, "--years", "2", "--seed", "1")
        self.assertEqual(code, 0, payload)
        return run.call_args_list[1].args[0], payload

    def _event(self, name: str) -> dict:
        return {
            "id": name,
            "at": {"year": 2027},
            "person": "jane",
            "action": "one_time_expense",
            "amount": 1000,
        }

    def test_each_file_changes_what_the_one_before_left(self):
        events = len(self.spec_data()["events"])
        changed, payload = self._compare({"events+": [self._event("one")]}, {"events+": [self._event("two")]})
        self.assertEqual(len(changed.events), events + 2)
        self.assertEqual([e.id for e in changed.events[-2:]], ["one", "two"])
        self.assertEqual(len(payload["changes"]["patch"]), 2)

    def test_a_deletion_in_a_later_file(self):
        self.assertIsNotNone(self.spec_data()["meta"].get("description"))
        changed, _ = self._compare({"meta": {"name": "Changed"}}, {"meta": {"description": None}})
        self.assertEqual((changed.meta.name, changed.meta.description), ("Changed", None))

    def test_one_file_is_reported_as_it_is(self):
        patch = {"meta": {"name": "Changed"}}
        self.assertEqual(self._compare(patch)[1]["changes"], {"patch": patch, "sets": []})


class TestChangeWithoutEffect(CliTestCase):
    def test_it_says_so(self):
        base = ("compare", str(self.spec_path), "--years", "2", "--seed", "1", "--set")
        for change, note in (
            (f"meta.name={self.spec_data()['meta']['name']}", "leaves the household as it was"),
            ("people[john].retirement_age=59", "no difference"),
        ):
            _, text, _ = invoke(*base, change)
            self.assertIn(note, text)
            _, payload = invoke_json(*base, change)
            self.assertIn(note, payload["note"])
        _, payload = invoke_json(*base, "people[john].spending.amount_annual=1000")
        self.assertNotIn("note", payload)

    def test_not_when_the_random_trials_differ(self):
        spec = api.example_spec("single_renter").model_dump(mode="json", exclude_none=True)
        spec["events"] = []
        bank = {"kind": "bank", "company": "Community Bank", "balance": 400000}
        spec["people"][0].update(age=86, birth="1940-01", jobs=[], public_pensions=[], accounts=[bank])
        path = str(self.write_spec(spec))
        # The one run of each outlives these years; some of the trials do not.
        change = ("--set", "people[sam].mortality=immortal", "--years", "6", "--seed", "2")
        _, payload = invoke_json("compare", path, *change)
        self.assertIn("no difference", payload["note"])
        _, payload = invoke_json("compare", path, *change, "--montecarlo", "6", "--workers", "1")
        trials = payload["montecarlo"]
        self.assertNotEqual(trials["base"]["final_net_worth"], trials["changed"]["final_net_worth"])
        self.assertNotIn("note", payload)


if __name__ == "__main__":
    unittest.main()
