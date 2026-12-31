# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The page has its own words for whatever the simulator finds in a household that the form's edits lead to, one after another
(needs Node 22.18 or later)."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from life_model import api
from life_model.spec.io import to_data

sys.path.append(str(Path(__file__).parent))
from test_bridge import load_bridge
from test_finding_texts import page_texts, unfit_words

EDITS = Path(__file__).with_name("visitor_edits.mjs")


def visited_households(bridge) -> dict:
    """What visitor_edits.mjs prints."""
    examples = {row["name"]: to_data(api.example_spec(row["name"])) for row in api.list_examples()}
    known = bridge.catalog()
    given = json.dumps({"examples": examples, "regions": known["regions"], "rates": known["rates"]})
    done = subprocess.run(["node", str(EDITS)], input=given, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr)
    return json.loads(done.stdout)


class TestVisitorEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = load_bridge()
        cls.households = visited_households(cls.bridge)
        found = {name: cls.bridge.validate(household) for name, household in cls.households.items()}
        # What a file has before any edit is not of the form's making.
        given = {name.partition(": ")[0]: findings for name, findings in found.items() if name.endswith(": unchanged")}
        known = {start: {finding["code"] for finding in findings} for start, findings in given.items()}
        cls.findings = [
            (name, finding)
            for name, findings in found.items()
            for finding in findings
            if name.startswith("new in ") or finding["code"] not in known[name.partition(": ")[0]]
        ]

    def test_every_finding_has_the_page_s_words(self):
        texts = page_texts([finding for _, finding in self.findings])
        unfit = {}
        for (name, finding), text in zip(self.findings, texts, strict=True):
            if problem := unfit_words(text):
                unfit.setdefault((finding["code"], problem), f"{name}: {finding['path']}: {text}")
        self.assertEqual(unfit, {})

    def test_the_edits_lead_to_events_out_of_order_and_to_savings_that_are_over(self):
        codes = {finding["code"] for _, finding in self.findings}
        self.assertGreaterEqual(
            codes, {"event_order", "contribution_plan_never_runs", "event_before_start", "event_after_end"}
        )
        self.assertGreater(len(codes), 25)


if __name__ == "__main__":
    unittest.main()
