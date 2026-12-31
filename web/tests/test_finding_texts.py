# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the page says of the findings that its form can lead to is in its own words (needs Node 22.18 or later)."""

import copy
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).parent))
from test_bridge import load_bridge
from test_form_edits import edited_households

TEXTS = Path(__file__).resolve().parents[1] / "src" / "components" / "findingText.ts"
PRINT = """
const { textOf } = await import(process.argv[1]);
const findings = JSON.parse(await new Response(process.stdin).text());
console.log(JSON.stringify(findings.map(textOf)));
"""

#: What a visitor can type or choose in the form: the edited household, where, and the value.
TYPED = [
    ("new in US: unchanged", "people.0.age", 67),
    ("new in US: unchanged", "people.0.public_pensions.0.claim_age", 60),
    ("new in US: unchanged", "meta.end_year", 2020),
    ("new in US: inflation 2.5%", "economy.inflation_pct", 0.025),
    ("new in US: add recurring_expense", "events.0.at.year", 2190),
    ("new in US: add recurring_expense", "events.0.at.year", 2010),
    ("new in US: add recurring_expense", "events.0.until", {"year": 2030}),
    ("new in US: add buy_home", "events.0.home.mortgage.original_amount", 245000),
    ("new in US: add buy_home", "events.0.home.mortgage.original_amount", 242400),
    ("new in US: add buy_home", "events.0.home.mortgage.original_amount", 100000),
    ("new in US: Alex: add car debt", "people.0.debts.0.payment_monthly", 10),
    ("new in US: Alex: benefit from the statement", "people.0.retirement_age", 58),
    ("married_homeowners: unchanged", "meta.start_year", 2010),
    ("new in CA: unchanged", "meta.start_year", 2020),
    ("new in CA: unchanged", "people.0.public_pensions.0.statement_at_65_monthly", 3000),
    ("new in CA: unchanged", "people.0.prior_residence.0.years", 40),
    ("new in CA: Alex: new in Canada", "meta.end_year", 2030),
    ("new in CA: add buy_home", "events.0.down_payment", 1000),
    ("new in CA: Alex: add rrsp", "people.0.age", 73),
]


def page_texts(findings: list[dict]) -> list[dict]:
    """What the page says of each finding."""
    command = ["node", "--input-type=module", "-e", PRINT, TEXTS.as_uri()]
    done = subprocess.run(command, input=json.dumps(findings), capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def unfit_words(text: dict) -> str | None:
    """What is not for a visitor in what the page says of a finding."""
    if text["path"] or not text["advice"]:
        return "no advice of the page's own"
    if re.search(r"^[\s,]|\s\s|(?:^|\s)'s\b", text["message"]):
        return "no name"
    shown = re.sub("“[^”]*” to", "", f"{text['message']} {text['advice']}")  # what to add with “Edit as text”
    found = re.search(r"\w_\w|\[\d|\bmeta\b|\bspec\b|\bcore\b|\bNone\b", shown)
    return found and found[0]


def with_value(household: dict, path: str, value) -> dict:
    changed = copy.deepcopy(household)
    *way, last = path.split(".")
    item = changed
    for step in way:
        item = item[int(step) if step.isdigit() else step]
    item[last] = value
    for person in changed["people"]:  # as the form keeps them
        if "birth" in person:
            person["birth"] = f"{changed['meta']['start_year'] - person['age']}-01"
    return changed


class TestFindingTexts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = load_bridge()
        edited = edited_households()
        typed = {f"{name}, {path} {value}": with_value(edited[name], path, value) for name, path, value in TYPED}
        cls.typed = {name: cls.bridge.validate(household) for name, household in typed.items()}
        formed = {name: cls.bridge.validate(household) for name, household in edited.items() if "linked" not in name}
        cls.findings = [(name, finding) for name, found in (formed | cls.typed).items() for finding in found]

    def test_what_is_typed_leads_to_findings(self):
        self.assertEqual([name for name, findings in self.typed.items() if not findings], [])

    def test_they_have_the_page_s_words(self):
        # For another code, add a text to findingText.ts, and to _CODES in bridge.py what it names from the message.
        texts = page_texts([finding for _, finding in self.findings])
        for (name, finding), text in zip(self.findings, texts, strict=True):
            with self.subTest(name, code=finding["code"]):
                self.assertIsNone(unfit_words(text), text)

    def test_a_last_year_before_the_first_is_one_finding(self):
        findings = self.typed["new in US: unchanged, meta.end_year 2020"]
        self.assertEqual([(finding["code"], finding["path"]) for finding in findings], [("years", "meta.end_year")])
        self.assertEqual(findings[0]["details"], {"end": "2020", "start": "2026"})

    def test_a_fee_that_counts_as_mortgage_insurance_says_how_to_change_that(self):
        path = "new in US: add buy_home, events.0.home.mortgage.original_amount"
        codes = [[f["code"] for f in self.typed[f"{path} {owed}"] if "fee" in f["code"]] for owed in (245000, 242400)]
        self.assertEqual(codes, [["financed_fee"], ["financed_fee_insurance"]])
        (finding,) = (f for f in self.typed[f"{path} 242400"] if "fee" in f["code"])
        self.assertIn("upfront_insurance: 0", finding["fix"])

    def test_a_key_given_twice_is_refused_with_its_lines(self):
        text = "meta: {name: Test, start_year: 2026}\npeople:\n  - id: pat\n    age: 40\n    name: Pat\n    age: 50\n"
        parsed = self.bridge.parse(text)
        self.assertIsNone(parsed["household"])
        (finding,) = parsed["findings"]
        self.assertEqual((finding["code"], finding["path"]), ("duplicate_key", "people[0].age"))
        self.assertIn("on line 4 and on line 6", finding["message"])
        again = self.bridge.parse('{"meta": {"name": "Test"},\n "meta": {"name": "Other"}}')
        self.assertIn("on line 1 and on line 2", again["findings"][0]["message"])

    def test_text_nested_too_deep_is_a_finding(self):
        parsed = self.bridge.parse("meta: " + "[" * 300 + "]" * 300)
        self.assertIsNone(parsed["household"])
        (finding,) = parsed["findings"]
        self.assertEqual(finding["code"], "text")
        self.assertIn("nested too deep", finding["message"])


if __name__ == "__main__":
    unittest.main()
