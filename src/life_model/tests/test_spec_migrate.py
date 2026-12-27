# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Migrating spec files of an earlier format (:mod:`life_model.spec.migrate`, ``life-model migrate``)."""

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

import yaml

from .. import cli
from ..spec import HouseholdSpec, loads, validate_spec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .test_cli import invoke, invoke_json

#: A format 1 household that uses everything format 2 moved, with a comment at every place one can go.
OLD = """\
# A synthetic household.
spec_version: 1  # the format
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  # The first person.
  - id: alex
    name: Alex
    age: 60
    # From the statement.
    social_security:  # as of 2025
      claim_age: 67  # full retirement age
      # Covered earnings.
      earnings_history:
        2020: 50000
      # Nothing after 2020.

    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        country: CA   # abroad
      - {id: shop, company: Shop, salary_annual: 100}
    accounts:
      - kind: bank
        balance: 100
      - {kind: tfsa, country: CA, balance: 5}  # opened in 2020
    us:
      # Worth it above the credit.
      feie: true  # Form 2555
      us_joint_election: false
      section_3121l_affiliates: [CA]
      healthcare:
        medicare: true  # at 65
    canada:
      cpp: {statement_at_65_monthly: 900}
      oas:
        residence_years_before_run: 3
      tfsa_room: 700
      rrsp_room: 50  # notice of assessment
      pension_split: auto
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    social_security: {claim_age: 70,
      earnings_history: {2020: 40000}}
# What happens.
events:
  - {action: retire, person: bo, at: {year: 2027}}
"""

NEW = """\
# A synthetic household.
spec_version: 2  # the format
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  # The first person.
  - id: alex
    name: Alex
    age: 60
    public_pensions:
      # From the statement.
      - program: social_security  # as of 2025
        claim_age: 67  # full retirement age
        # Covered earnings.
        earnings_history:
          2020: 50000
        # Nothing after 2020.
      - {program: ca_cpp, statement_at_65_monthly: 900}
      - program: ca_oas
        residence_years_before_run: 3

    retirement_age: 65
    spending: {amount_annual: 30000}
    jobs:
      - id: office
        company: Works
        salary_annual: 50000
        country: CA   # abroad
        covered_by_agreement: [US]
      - {id: shop, company: Shop, salary_annual: 100}
    accounts:
      - kind: bank
        balance: 100
      - {kind: tfsa, country: CA, balance: 5, opening_room: 700}  # opened in 2020
      - {kind: rrsp, country: CA, opening_room: 50}  # notice of assessment
    healthcare:
      medicare: true  # at 65
  - id: bo
    name: Bo
    age: 58
    retirement_age: 65
    spending: {amount_annual: 0}
    public_pensions:
      - {program: social_security, claim_age: 70,
        earnings_history: {2020: 40000}}
tax_elections:
  # Worth it above the credit.
  - {election: foreign_earned_income_exclusion, person: alex}  # Form 2555
  - {election: pension_split, person: alex, share: auto}
# What happens.
events:
  - {action: retire, person: bo, at: {year: 2027}}
"""


def _person(**fields) -> dict:
    return {
        "spec_version": 1,
        "meta": {"name": "x", "start_year": 2026},
        "people": [
            {"id": "alex", "name": "Alex", "age": 40, "retirement_age": 65, "spending": {"amount_annual": 1}, **fields}
        ],
    }


class TestTheText(unittest.TestCase):
    def test_every_move_keeps_its_comments(self):
        result = migrate_text(OLD)
        self.assertEqual(result.text, NEW)
        self.assertTrue(result.comments_kept)
        self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(OLD))[0])
        self.assertEqual(
            [str(change) for change in result.changes],
            [
                "spec_version: 1 -> spec_version: 2",
                "people[0].social_security -> people[0].public_pensions[0] (program: social_security)",
                "people[0].canada.cpp -> people[0].public_pensions[1] (program: ca_cpp)",
                "people[0].canada.oas -> people[0].public_pensions[2] (program: ca_oas)",
                "people[0].us.healthcare -> people[0].healthcare",
                "people[0].us.feie -> tax_elections[0] (election: foreign_earned_income_exclusion)",
                "people[0].canada.pension_split -> tax_elections[1] (election: pension_split)",
                "people[0].canada.tfsa_room -> people[0].accounts[1].opening_room (tfsa)",
                "people[0].canada.rrsp_room -> people[0].accounts[2].opening_room (rrsp)",
                "people[0].us.section_3121l_affiliates -> people[0].jobs[0].covered_by_agreement",
                "people[1].social_security -> people[1].public_pensions[0] (program: social_security)",
            ],
        )

    def test_the_result_is_a_spec(self):
        spec = loads(migrate_text(OLD).text)
        self.assertEqual(spec.person("alex").public_pension("social_security").claim_age, 67)
        self.assertEqual(spec.tax_elections[0].election, "foreign_earned_income_exclusion")
        self.assertEqual(spec.person("alex").jobs[0].covered_by_agreement, ["US"])

    def test_a_current_file_is_left_alone(self):
        again = migrate_text(NEW)
        self.assertEqual((again.text, again.changes), (NEW, []))

    def test_a_layout_the_editor_does_not_handle_is_written_out_again(self):
        one_line = yaml.safe_dump(_person(social_security={"claim_age": 67}), default_flow_style=True)
        anchored = OLD.replace("social_security:  #", "social_security: &ss  #")
        first_key = "spec_version: 1\nmeta: {name: x, start_year: 2026}\npeople:\n- social_security: {claim_age: 67}\n"
        for text, kept in ((one_line, True), (anchored, False), (first_key + "  id: a  # me\n", False)):
            with self.subTest(text=text[:60]):
                result = migrate_text(text, "yaml")
                self.assertEqual(yaml.safe_load(result.text), migrate_data(yaml.safe_load(text))[0])
                self.assertEqual(result.comments_kept, kept)

    def test_json(self):
        data = yaml.safe_load(OLD)
        data["people"] = json.loads(json.dumps(data["people"]))
        result = migrate_text(json.dumps(data))
        self.assertEqual(json.loads(result.text), migrate_data(data)[0])

    def test_unreadable_text(self):
        with self.assertRaisesRegex(MigrationError, "not readable as YAML"):
            migrate_text("a: [")


class TestTheData(unittest.TestCase):
    def test_the_input_is_not_changed(self):
        data = yaml.safe_load(OLD)
        before = copy.deepcopy(data)
        migrate_data(data)
        self.assertEqual(data, before)

    def test_the_us_block_spelling_of_a_field_is_the_persons_field(self):
        block = {"social_security": {"claim_age": 67}, "widowed_year": 2020, "us_joint_election": True}
        spec, _ = migrate_data(_person(us=block))
        (person,) = spec["people"]
        self.assertNotIn("us", person)
        self.assertEqual(person["public_pensions"], [{"program": "social_security", "claim_age": 67}])
        self.assertEqual(person["widowed_year"], 2020)
        self.assertEqual(spec["tax_elections"], [{"election": "nonresident_spouse_as_resident", "person": "alex"}])

    def test_what_sets_nothing_is_dropped_and_said(self):
        spec, changes = migrate_data(_person(us={"feie": False}, social_security=None))
        self.assertNotIn("tax_elections", spec)
        self.assertEqual(set(spec["people"][0]) & {"us", "social_security", "public_pensions"}, set())
        self.assertEqual(
            [str(change) for change in changes[1:]],
            ["people[0].social_security -> dropped: it sets nothing", "people[0].us -> dropped: it sets nothing"],
        )

    def test_affiliates_without_a_job_there_are_reported(self):
        _, changes = migrate_data(_person(us={"section_3121l_affiliates": ["CA"]}))
        self.assertIn("dropped: the person has no job in those countries", str(changes[-1]))

    def test_what_it_cannot_settle_is_an_error(self):
        ss = {"claim_age": 67}
        room = [{"kind": "tfsa", "country": "CA", "opening_room": 1}]
        for data, message in (
            (_person(social_security=ss, us={"social_security": ss}), "gives social_security twice"),
            (_person(widowed_year=2020, us={"widowed_year": 2020}), "gives widowed_year twice"),
            (_person(accounts=room, canada={"tfsa_room": 2}), "keep one"),
            (_person(us={"nope": 1}), "us.nope is not a field of format 1"),
            ({**_person(), "spec_version": 9}, "spec_version 9 is not a format"),
            ({"people": {"alex": {"social_security": ss}}}, "a change file is migrated by hand"),
            ([], "not a mapping"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(MigrationError, message):
                migrate_data(data)


class TestAnOldSpecIsRefused(unittest.TestCase):
    def test_a_format_1_file_says_how_to_migrate_it(self):
        (finding,) = validate_spec(yaml.safe_load(OLD))
        self.assertEqual(finding.code, "schema.outdated_spec")
        self.assertIn("life-model migrate", finding.message)

    def test_a_moved_field_says_where_it_went(self):
        for name, value in (("social_security", {}), ("us", {}), ("canada", {})):
            data = _person(**{name: value})
            del data["spec_version"]
            with self.subTest(name=name):
                self.assertTrue(outdated(data).startswith(f"people[0].{name} is "))
                with self.assertRaisesRegex(ValueError, re.escape(f"people[0].{name} is ")):
                    HouseholdSpec.model_validate(data)

    def test_the_guide_the_messages_name_exists(self):
        root = Path(__file__).resolve().parents[3]
        if not (root / "docs").is_dir():
            self.skipTest("the docs are not installed")
        guide = (root / "docs" / "migrating-specs.md").read_text(encoding="utf-8")
        for old in ("feie", "us_joint_election", "section_3121l_affiliates", "pension_split", "tfsa_room", "rrsp_room"):
            self.assertIn(old, guide)


class TestTheCommand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.path = self.tmp / "house.yaml"
        self.path.write_text(OLD)

    def test_it_reports_and_writes_nothing_by_default(self):
        code, out, _ = invoke("migrate", str(self.path))
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("people[0].us.feie -> tax_elections[0]", out)
        self.assertIn("nothing written", out)
        self.assertEqual(self.path.read_text(), OLD)

    def test_write_keeps_the_original(self):
        current = self.tmp / "current.yaml"
        current.write_text(NEW)
        code, payload = invoke_json("migrate", str(self.path), str(current), "--write")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(self.path.read_text(), NEW)
        self.assertEqual((self.tmp / "house.yaml.bak").read_text(), OLD)
        self.assertFalse((self.tmp / "current.yaml.bak").exists())
        self.assertEqual([row["written"] for row in payload["files"]], [str(self.path), None])
        self.assertEqual(payload["files"][0]["findings"], [])

    def test_it_never_replaces_a_backup_or_an_output(self):
        backup = self.tmp / "house.yaml.bak"
        backup.write_text("mine")
        self.assertEqual(invoke("migrate", str(self.path), "--write")[0], cli.EXIT_INVALID)
        self.assertEqual(invoke("migrate", str(self.path), "--output", str(backup))[0], cli.EXIT_INVALID)
        self.assertEqual((backup.read_text(), self.path.read_text()), ("mine", OLD))

    def test_output(self):
        target = self.tmp / "new.yaml"
        self.assertEqual(invoke("migrate", str(self.path), "--output", str(target))[0], cli.EXIT_OK)
        self.assertEqual((target.read_text(), self.path.read_text()), (NEW, OLD))
        code = invoke("migrate", str(self.path), str(target), "--output", str(self.tmp / "x.yaml"))[0]
        self.assertEqual(code, cli.EXIT_INVALID)

    def test_one_bad_file_leaves_every_file_alone(self):
        bad = self.tmp / "bad.yaml"
        bad.write_text("spec_version: 1\n")
        code, _, err = invoke("migrate", str(self.path), str(bad), "--write")
        self.assertEqual(code, cli.EXIT_INVALID)
        self.assertIn("bad.yaml: not a household spec", err)
        self.assertEqual(self.path.read_text(), OLD)

    def test_what_is_still_wrong_is_reported(self):
        self.path.write_text(OLD.replace("age: 58", "age: old"))
        code, out, _ = invoke("migrate", str(self.path))
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("still not valid", out)
        self.assertIn("people[1].age", out)


if __name__ == "__main__":
    unittest.main()
