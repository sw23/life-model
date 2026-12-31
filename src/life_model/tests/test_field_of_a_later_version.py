# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A spec with a field that this version does not know, as a later one may have written it: the error says what to do."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import yaml

from .. import api, cli
from ..spec import SpecValidationError
from ..spec.validate import validate_spec
from .spec_helpers import minimal

FIX = (
    "check the spelling of {!r} (docs/household-spec.md has the fields), or upgrade life-model: a later version may have "
    "added it."
)


def _household() -> dict:
    data = {"spec_version": 2, **minimal()}
    data["people"][0]["accounts"][0]["minimum_balance"] = 100
    data["new_block"] = {"a": 1}
    return data


class TestFieldOfALaterVersion(unittest.TestCase):
    def _check(self, findings: list) -> None:
        self.assertEqual(
            sorted((f.code, f.path, f.fix) for f in findings),
            [
                ("schema.extra_forbidden", "new_block", FIX.format("new_block")),
                ("schema.extra_forbidden", "people[0].accounts[0].minimum_balance", FIX.format("minimum_balance")),
            ],
        )

    def test_the_validator(self):
        self._check(validate_spec(_household()))

    def test_a_run(self):
        with self.assertRaises(SpecValidationError) as caught:
            api.run(_household())
        self._check(caught.exception.findings)

    def test_the_command_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "h.yaml"
            path.write_text(yaml.safe_dump(_household()))
            for command in ("validate", "run"):
                with self.subTest(command):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = cli.main([command, str(path)])
                    self.assertEqual(code, 2)
                    self.assertIn(
                        "upgrade life-model: a later version may have added it", out.getvalue() + err.getvalue()
                    )

    def test_other_errors_of_the_schema_have_no_such_advice(self):
        data = minimal()
        data["people"][0]["age"] = "old"
        (finding,) = validate_spec(data)
        self.assertIsNone(finding.fix)


if __name__ == "__main__":
    unittest.main()
