# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The spousal benefit and the full retirement age of the birth year are paid unless a household says otherwise.

The benefits of the couples are worked by hand from the statute. The one Alex has: born in June 1958, full retirement age
66 and 8 months (42 U.S.C. 416(l); 20 CFR 404.409(a)), so February 2025. A claim at 67, June 2025, earns 4 months of
credits of 2/3 of 1% (402(w)): $3,000 x 1.026667 = $3,080 a month."""

import contextlib
import copy
import inspect
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from ..api import run
from ..cli import main
from ..countries.us.agents.social_security import SocialSecurity
from ..spec import build_model, dumps, loads, spec_from_model
from ..spec import schema as s
from ..spec.migrate import migrate_data, migrate_text
from ..spec.validate import validate_spec

COUPLE = yaml.safe_load("""
spec_version: 2
meta: {name: Couple, start_year: 2026, end_year: 2026}
people:
- id: alex
  name: Alex
  age: 67
  birth: 1958-06
  retirement_age: 67
  spending: {amount_annual: 50000, growth_pct: economy}
  residency: [{state: CA}]
  accounts: [{kind: bank, balance: 300000}]
  public_pensions: [{program: social_security, claim_age: 67, pia_override_monthly: 3000}]
- id: sam
  name: Sam
  age: 67
  birth: 1959-01
  retirement_age: 67
  residency: [{state: CA}]
  accounts: [{kind: bank, balance: 1000}]
  public_pensions: [{program: social_security, claim_age: 67, pia_override_monthly: 400}]
relationships: {marriages: [{spouses: [alex, sam], year: 1985}]}
""")
FLAGS = ("spousal_benefit", "fra_from_birth_year")


def _couple(sam=None, sams_pension=None, both=None):
    data = copy.deepcopy(COUPLE)
    data["people"][1].update(sam or {})
    data["people"][1]["public_pensions"][0].update(sams_pension or {})
    for person in data["people"]:
        person["public_pensions"][0].update(both or {})
    return data


def _alone():
    data = copy.deepcopy(COUPLE)
    del data["people"][1], data["relationships"]
    return data


def _benefits(data):
    return float(run(data, seed=1, checks="off").model_frame["SS Income"].iloc[0])


class TestBenefitsByLaw(unittest.TestCase):
    """The year's benefits of the two, each check in whole dollars."""

    ALEX = 12 * 3080

    def test_a_small_benefit_is_topped_up_to_half_the_spouses(self):
        # Sam: full retirement age 66 and 10 months, November 2025, so a claim in January 2026 has 2 months of credits:
        # $400 x 1.013333 = $405.30, paid as $405. Half of Alex's $3,000 less that is $1,094.70 (402(b)(2), (k)(3)(A)).
        self.assertEqual(_benefits(_couple()), self.ALEX + 12 * (405 + 1094))

    def test_a_benefit_over_half_the_spouses_gets_nothing_more(self):
        # $1,600 x 1.013333 = $1,621.33, and half of Alex's $3,000 is less.
        self.assertEqual(_benefits(_couple(sams_pension={"pia_override_monthly": 1600})), self.ALEX + 12 * 1621)

    def test_an_early_claim_reduces_both(self):
        # Born in February 1962, full retirement age 67: a claim in February 2026, at 64, is 36 months early. The own $400
        # loses 36 x 5/9 of 1% = 20%, $320; the $1,100 on top loses 36 x 25/36 of 1% = 25%, $825 (402(q)(1), (3)(B)).
        sam = {"birth": "1962-02", "age": 63, "retirement_age": 64}
        self.assertEqual(_benefits(_couple(sam, {"claim_age": 64})), self.ALEX + 11 * (320 + 825))

    def test_false_turns_each_off(self):
        self.assertEqual(_benefits(_couple(both=dict.fromkeys(FLAGS, False))), 12 * (3000 + 400))
        self.assertEqual(_benefits(_couple(both={"spousal_benefit": False})), 12 * (3080 + 405))
        self.assertEqual(_benefits(_couple(both={"fra_from_birth_year": False})), 12 * (3000 + 400 + 1100))


class TestTheDefault(unittest.TestCase):
    def test_the_spec_and_the_constructor_agree(self):
        parameters = inspect.signature(SocialSecurity).parameters
        for flag in FLAGS:
            self.assertIs(s.SocialSecurity.model_fields[flag].default, True)
            self.assertIs(parameters[flag].default, True)

    def test_a_saved_household_writes_false_and_not_true(self):
        for value, written in ((False, True), (True, False)):
            data = _couple(both=dict.fromkeys(FLAGS, value))
            for saved in (
                dumps(loads(yaml.safe_dump(data))),
                dumps(spec_from_model(build_model(loads(yaml.safe_dump(data))))),
            ):
                for entry in (person["public_pensions"][0] for person in yaml.safe_load(saved)["people"]):
                    self.assertEqual([flag for flag in FLAGS if flag in entry], list(FLAGS) if written else [])
                    self.assertNotIn(True, [entry.get(flag) for flag in FLAGS])


class TestTheFindings(unittest.TestCase):
    def test_neither_choice_is_a_finding(self):
        for data in (_couple(), _alone(), _couple(both=dict.fromkeys(FLAGS, False))):
            about = [f.code for f in validate_spec(data) if any(flag in f.path + f.message for flag in FLAGS)]
            self.assertEqual(about, [])
            self.assertNotIn("ss_fra_by_birth_year", [f.code for f in validate_spec(data)])

    def test_the_migration_drops_the_code_that_no_warning_has(self):
        data = _alone()
        data["meta"]["accepted_warnings"] = ["ss_fra_by_birth_year", "no_health_coverage"]
        self.assertEqual([f.code for f in validate_spec(data)], ["schema.outdated_spec"])  # (which says to migrate it)
        migrated, changes = migrate_data(data)
        self.assertEqual(migrated["meta"]["accepted_warnings"], ["no_health_coverage"])
        self.assertIn("dropped: no warning has this code", [change.new for change in changes])


class TestTheMigration(unittest.TestCase):
    """A file of format 1 gets the law's default, and the migration says so."""

    FORMAT_1 = """\
spec_version: 1
people:
- id: alex
  social_security: {claim_age: 67}
- id: sam
  us:
    social_security: {claim_age: 67, spousal_benefit: false, fra_from_birth_year: true}
"""

    def test_it_writes_nothing_and_lists_what_is_left_out(self):
        result = migrate_text(self.FORMAT_1)
        entries = [person["public_pensions"][0] for person in yaml.safe_load(result.text)["people"]]
        self.assertEqual([flag for flag in FLAGS if flag in entries[0]], [])
        self.assertEqual([entries[1][flag] for flag in FLAGS], [False, True])
        place = "people[0].public_pensions[0]"
        self.assertEqual(
            [str(default) for default in result.defaults],
            [f"{place}.{flag} (Social Security): true, was false" for flag in FLAGS],
        )
        self.assertEqual(migrate_text(result.text).defaults, [])

    def test_the_command_reports_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "household.yaml"
            path.write_text(self.FORMAT_1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["migrate", str(path), "--json"])
            row = json.loads(out.getvalue())["files"][0]
            field = "people[0].public_pensions[0].spousal_benefit"
            self.assertEqual(row["changed_defaults"][0], {"field": field, "was": False, "now": True})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["migrate", str(path)])
            self.assertIn(f"    {field} (Social Security): true, was false", out.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()
