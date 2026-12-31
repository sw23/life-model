# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The codes the docs give for a spec of another format are those of the findings (``life-model validate --json``)."""

import re
import unittest
from pathlib import Path

from ..spec.validate import validate_spec
from .spec_helpers import minimal

DOCS = Path(__file__).parents[3] / "docs"


class TestDocumentedFormatCodes(unittest.TestCase):
    def test_the_docs_name_the_codes_that_are_printed(self):
        printed = {
            finding.code for version in (1, 3) for finding in validate_spec({**minimal(), "spec_version": version})
        }
        self.assertEqual(printed, {"schema.outdated_spec", "schema.newer_spec"})
        named = set()
        for path in DOCS.rglob("*.md"):
            named |= set(re.findall(r"`([\w.]*(?:outdated|newer)_spec)`", path.read_text()))
        self.assertEqual(named, printed)


if __name__ == "__main__":
    unittest.main()
