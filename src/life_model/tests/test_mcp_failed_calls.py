# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A failed MCP call is marked as one (``isError``) and keeps the body that says why; an answer that a household is not
valid is no failed call."""

import json
import unittest

from .test_mcp import HAS_MCP
from .test_mcp_calls import RENTER, _Session


@unittest.skipUnless(HAS_MCP, "the mcp extra is not installed (pip install 'life-model[mcp]')")
class TestFailedCalls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = _Session()
        cls.addClassCleanup(cls.client.close)

    def _call(self, tool: str, **arguments) -> tuple[bool, dict]:
        """``(isError, body)`` of a call; the text and the structured body are the same."""
        (result,) = self.client.results([self.client.start(tool, **arguments)])
        body = json.loads(result["content"][0]["text"])
        self.assertEqual(result["structuredContent"], body)
        return result.get("isError", False), body

    def test_every_kind_of_failure_is_marked(self):
        broken_event = {"action": "retire", "person": "sam", "at": {"year": 1999}}
        for tool, arguments, kind in (
            ("run_household", {}, "validation"),  # no household
            ("run_household", {"example": "no_such_example"}, "validation"),
            ("run_household", {"spec_path": "does/not/exist.yaml"}, "validation"),
            ("run_household", {"spec": "meta: {name: [x\npeople: : 1\n"}, "validation"),
            ("explain_year", {"example": "single_renter", "year": 1990}, "validation"),
            ("compare_change", {"example": "single_renter"}, "validation"),  # no change
            ("compare_change", {"example": "single_renter", "change": {"events+": [broken_event]}}, "validation"),
            ("reconcile_household", {"example": "single_renter", "year": 2026}, "validation"),  # no records
        ):
            with self.subTest(tool=tool, arguments=arguments):
                marked, body = self._call(tool, **arguments)
                self.assertTrue(marked, body)
                self.assertFalse(body["ok"])
                self.assertEqual(body["error"]["kind"], kind)
                self.assertTrue(body["error"]["message"])
                self.assertIn("findings", body)

    def test_the_findings_of_a_refused_household_are_in_the_body(self):
        marked, body = self._call("run_household", spec={"meta": {"start_year": 2026}, "people": []})
        self.assertTrue(marked)
        self.assertTrue(body["findings"])
        self.assertEqual({"level", "path", "message", "fix", "code"}, set(body["findings"][0]))

    def test_an_answer_is_not_marked(self):
        marked, body = self._call("run_household", **RENTER)
        self.assertEqual((marked, body["ok"]), (False, True))

    def test_findings_are_what_validate_household_answers(self):
        """The validator did its work: ``valid`` says what it found, also for text it cannot read."""
        for spec in ({"meta": {"start_year": 2026}, "people": []}, "meta: {name: [x\npeople: : 1\n"):
            with self.subTest(spec=spec):
                marked, body = self._call("validate_household", spec=spec)
                self.assertFalse(marked)
                self.assertTrue(body["ok"])
                self.assertFalse(body["valid"])
                self.assertTrue(body["findings"])
        marked, body = self._call("validate_household")  # nothing to validate
        self.assertEqual((marked, body["ok"]), (True, False))


if __name__ == "__main__":
    unittest.main()
