# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A ``--set`` value that looks like a date and is none is invalid input (exit code 2), as in a file."""

import unittest

from .. import api
from .test_cli import invoke_json


class TestUnreadableAssignment(unittest.TestCase):
    def test_an_impossible_date(self):
        for value in ("2026-13-45", "2026-02-30", "{at: 2026-13-45}"):
            with self.subTest(value=value), self.assertRaises(api.InputError) as caught:
                api.parse_assignment(f"people[sam].birth={value}")
            self.assertIn("people[sam].birth", str(caught.exception))

    def test_the_command_exits_2(self):
        change = ("--set", "people[sam].birth=2026-13-45")
        code, payload = invoke_json("compare", "--example", "single_renter", *change)
        self.assertEqual((code, payload["error"]["kind"]), (2, "validation"))
        self.assertIn("month must be in 1..12", payload["error"]["message"])


if __name__ == "__main__":
    unittest.main()
