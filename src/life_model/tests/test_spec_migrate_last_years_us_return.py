# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``life-model migrate`` moves last year's tax and AGI from an estimated tax policy to the U.S. return in the payer's
``tax_history``, in files of format 1 and in earlier ones of format 2."""

import copy
import json
import re
import unittest
from pathlib import Path

import yaml

from ..spec import HouseholdSpec, loads, validate_spec
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated

HEAD = """spec_version: 2
meta: {name: last year, start_year: 2026, end_year: 2027, default_state: TX}
people:
  - id: alex
    name: Alex
    age: 50
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts: [{kind: bank, company: Bank, balance: 1000}]
"""
BLAIR = """  - id: blair
    name: Blair
    age: 50
    retirement_age: 65
    spending: {amount_annual: 0}
    accounts: [{kind: bank, company: Bank, balance: 1000}]
"""
OLD = "estimated_payments:\n  - {person: alex, policy: safe_harbor, prior_year_tax: 8000, prior_year_agi: 60000}\n"
RETURN = {"year": 2025, "tax": 8000, "agi": 60000}
OLD_BLOCK = {"person": "alex", "policy": "safe_harbor", "prior_year_tax": 8000, "prior_year_agi": 60000}
MARRIED = {"marriages": [{"spouses": ["alex", "blair"]}]}


def household(*paid: dict, **more) -> dict:
    return yaml.safe_load(HEAD + BLAIR) | {"estimated_payments": list(paid)} | copy.deepcopy(more)


def returns(data: dict) -> dict:
    """The returns in each person's history, by id."""
    return {p["id"]: p["tax_history"]["us"]["returns"] for p in data["people"] if "tax_history" in p}


class TestTheMove(unittest.TestCase):
    maxDiff = None

    def test_format_2(self):
        found, (change,) = migrate_data(yaml.safe_load(HEAD + OLD))
        self.assertEqual(found["estimated_payments"], [{"person": "alex", "policy": "safe_harbor"}])
        self.assertEqual(returns(found), {"alex": [RETURN]})
        self.assertEqual(change.old, "estimated_payments[0] (person: alex): prior_year_tax, prior_year_agi")
        self.assertEqual(change.new, "people[0].tax_history.us.returns[0] (year: 2025)")
        self.assertIsNone(outdated(found))
        self.assertEqual(migrate_data(found), (found, []))
        self.assertEqual([f for f in validate_spec(HouseholdSpec.model_validate(found)) if f.level == "error"], [])

    def test_format_1(self):
        """0.6.0's place, in the person or in their ``us`` block."""
        policy = {key: value for key, value in OLD_BLOCK.items() if key != "person"}
        for where in ({"estimated_payments": policy}, {"us": {"estimated_payments": policy}}):
            with self.subTest(where=where):
                data = yaml.safe_load(HEAD) | {"spec_version": 1}
                data["people"][0] |= copy.deepcopy(where)
                found, _ = migrate_data(data)
                self.assertEqual(found, migrate_data(yaml.safe_load(HEAD + OLD))[0])
                text = yaml.safe_dump(data, sort_keys=False)
                self.assertEqual(yaml.safe_load(migrate_text(text).text), found)

    def test_every_policy_and_what_it_has(self):
        tax, agi = "prior_year_tax", "prior_year_agi"
        for policy in ({"policy": "current_year"}, {"quarterly": 500}, {"quarterly": [1, 2, 3, 4]}):
            for given, expected, moved in (
                ({tax: 8000}, {"tax": 8000}, tax),
                ({agi: 60000}, {"agi": 60000}, agi),
                ({agi: 60000, tax: 0}, {"tax": 0, "agi": 60000}, f"{tax}, {agi}"),
                ({tax: 8000, agi: None}, {"tax": 8000}, tax),
            ):
                with self.subTest(policy=policy, given=given):
                    found, changes = migrate_data(household({"person": "alex", **policy, **given}))
                    self.assertEqual(found["estimated_payments"], [{"person": "alex", **policy}])
                    self.assertEqual(returns(found), {"alex": [{"year": 2025, **expected}]})
                    self.assertEqual(changes[-1].old, f"estimated_payments[0] (person: alex): {moved}")

    def test_an_unset_one_is_dropped(self):
        found, (change,) = migrate_data(household({"person": "alex", "quarterly": 5, "prior_year_tax": None}))
        self.assertEqual(found["estimated_payments"], [{"person": "alex", "quarterly": 5}])
        self.assertEqual((returns(found), change.new), ({}, "dropped: it is unset"))

    def test_the_year_is_the_one_before_the_run(self):
        for meta, year in (({"start_year": 2024}, 2023), ({"start": "2026-07"}, 2025), ({"start": "2027-01"}, 2026)):
            with self.subTest(meta=meta):
                found, _ = migrate_data(household(OLD_BLOCK, meta={"name": "x", **meta}))
                self.assertEqual(returns(found)["alex"][0]["year"], year)
        with self.assertRaisesRegex(MigrationError, "meta gives no start_year"):
            migrate_data(household(OLD_BLOCK, meta={"name": "x"}))

    def test_somebody_who_is_not_there(self):
        with self.assertRaisesRegex(MigrationError, r"estimated_payments\[0\] names 'lee', who is no person"):
            migrate_data(household(OLD_BLOCK | {"person": "lee"}))

    def test_beside_what_the_history_has(self):
        older = {"year": 2024, "tax": 1, "agi": 2}
        for given, expected in (
            ({}, {"us": {"returns": [RETURN]}}),
            (
                {"canada": {"designated_years": [2020]}},
                {"canada": {"designated_years": [2020]}, "us": {"returns": [RETURN]}},
            ),
            (
                {"us": {"ira_deducted_after_70_half": 5}},
                {"us": {"ira_deducted_after_70_half": 5, "returns": [RETURN]}},
            ),
            ({"us": {"returns": []}}, {"us": {"returns": [RETURN]}}),
            ({"us": {"returns": [older]}}, {"us": {"returns": [older, RETURN]}}),
            ({"us": {"returns": [RETURN]}}, {"us": {"returns": [RETURN]}}),
        ):
            with self.subTest(given=given):
                data = household(OLD_BLOCK)
                data["people"][0]["tax_history"] = copy.deepcopy(given)
                found, _ = migrate_data(data)
                self.assertEqual(found["people"][0]["tax_history"], expected)
                text = yaml.safe_dump(data, sort_keys=False)
                self.assertEqual(yaml.safe_load(migrate_text(text).text), found)
        data["people"][0]["tax_history"] = {"us": {"returns": [RETURN | {"tax": 9}]}}
        with self.assertRaisesRegex(MigrationError, r"people\[0\]\.tax_history\.us\.returns\[0\].*keep one"):
            migrate_data(data)
        with self.assertRaisesRegex(MigrationError, "keep one"):
            migrate_data(household(OLD_BLOCK, OLD_BLOCK | {"prior_year_tax": 1}))


class TestACouple(unittest.TestCase):
    OTHER = OLD_BLOCK | {"person": "blair"}

    def test_the_same_return_on_both(self):
        found, _ = migrate_data(household(OLD_BLOCK, self.OTHER, relationships=MARRIED))
        self.assertEqual(returns(found), {"alex": [RETURN], "blair": [RETURN]})

    def test_two_figures_for_a_joint_return(self):
        """The run went by the first spouse's, whichever policy is listed first: the other says nothing of the joint return."""
        for change in ({"prior_year_tax": 3000}, {"prior_year_agi": None}):
            other = self.OTHER | change
            for paid in ([OLD_BLOCK, other], [other, OLD_BLOCK]):
                with self.subTest(change=change, first=paid[0]["person"]):
                    data = household(*paid, relationships=MARRIED)
                    found, changes = migrate_data(data)
                    self.assertEqual(returns(found), {"alex": [RETURN]})
                    self.assertEqual(
                        found["estimated_payments"],
                        [{"person": one["person"], "policy": "safe_harbor"} for one in paid],
                    )
                    (dropped,) = [one for one in changes if "blair" in one.old]
                    self.assertRegex(dropped.new, "dropped: .*joint return.*alex's")
                    text = yaml.safe_dump(data, sort_keys=False)
                    self.assertEqual(yaml.safe_load(migrate_text(text).text), found)
                    self.assertEqual([f for f in validate_spec(found) if f.level == "error"], [])

    def test_the_first_spouse_without_a_tax(self):
        paid = {"person": "alex", "quarterly": 1, "prior_year_agi": 5}
        found, _ = migrate_data(household(paid, self.OTHER, relationships=MARRIED))
        self.assertEqual(returns(found), {"blair": [RETURN]})

    def test_two_returns(self):
        """Each keeps their own when last year's returns were two: separate ones, or a wedding still to come."""
        other = self.OTHER | {"prior_year_tax": 3000}
        both = {"alex": [RETURN], "blair": [RETURN | {"tax": 3000}]}
        separately = {"election": "married_filing_separately", "person": "blair"}
        wedding = {"action": "marry", "person": "alex", "spouse": "blair", "at": {"year": 2026, "month": 5}}
        for name, more in {
            "not married": {},
            "separate returns": {"relationships": MARRIED, "tax_elections": [separately]},
            "separate for a while": {"relationships": MARRIED, "tax_elections": [separately | {"until": 2026}]},
            "a wedding": {"events": [wedding]},
            "a later marriage": {"relationships": {"marriages": [{"spouses": ["alex", "blair"], "year": 2027}]}},
        }.items():
            with self.subTest(name=name):
                self.assertEqual(returns(migrate_data(household(OLD_BLOCK, other, **more))[0]), both)
        later = [separately | {"from": 2027}]
        joint = household(OLD_BLOCK, other, relationships=MARRIED, tax_elections=later)
        self.assertEqual(returns(migrate_data(joint)[0]), {"alex": [RETURN]})

    def test_separate_returns_in_format_1(self):
        """The marriage's ``filing_status`` said it."""
        data = household(relationships={"marriages": [{"spouses": ["alex", "blair"], "filing_status": "separate"}]})
        del data["estimated_payments"]
        data["spec_version"] = 1
        for person, tax in zip(data["people"], (8000, 3000), strict=True):
            person["estimated_payments"] = {"policy": "safe_harbor", "prior_year_tax": tax, "prior_year_agi": 60000}
        found, _ = migrate_data(data)
        self.assertEqual(returns(found), {"alex": [RETURN], "blair": [RETURN | {"tax": 3000}]})


class TestTheText(unittest.TestCase):
    maxDiff = None

    def test_the_figures_go_with_their_comments(self):
        old = (
            HEAD + BLAIR + "estimated_payments:\n"
            "  # Alex's vouchers.\n"
            "  - person: alex\n"
            "    policy: safe_harbor\n"
            "    # Form 1040, 2025\n"
            "    prior_year_tax: 8000\n"
            "    prior_year_agi: 60000  # line 11\n"
        )
        new = (
            HEAD + "    # Form 1040, 2025\n    # line 11\n    tax_history:\n"
            "      us: {returns: [{year: 2025, tax: 8000, agi: 60000}]}\n" + BLAIR + "estimated_payments:\n"
            "  # Alex's vouchers.\n"
            "  - person: alex\n"
            "    policy: safe_harbor\n"
        )
        moved = migrate_text(old)
        self.assertEqual(yaml.safe_load(moved.text), yaml.safe_load(new))
        self.assertTrue(moved.comments_kept)
        for comment in ("# Alex's vouchers.", "# Form 1040, 2025", "# line 11"):
            self.assertEqual(moved.text.count(comment), 1)
        self.assertLess(moved.text.index("# line 11"), moved.text.index("id: blair"))

    def test_every_layout_parses_to_the_same(self):
        for name, paid in {
            "one line": "estimated_payments: [{person: alex, policy: safe_harbor, prior_year_tax: 8000}]  # C1\n",
            "items on one line": OLD.rstrip() + "  # C1\n",
            "the first field": "estimated_payments:\n  - prior_year_tax: 8000  # C1\n    person: alex  # C2\n"
            "    quarterly: 5\n",
        }.items():
            for history in ("", "    tax_history: {us: {ira_deducted_after_70_half: 5}}  # C3\n"):
                with self.subTest(name=name, history=history):
                    text = HEAD + history + paid
                    moved = migrate_text(text)
                    self.assertEqual(yaml.safe_load(moved.text), migrate_data(yaml.safe_load(text))[0])
                    if history and name == "the first field":  # its comment has no place on the history's one line
                        self.assertFalse(moved.comments_kept)
                        continue
                    self.assertTrue(moved.comments_kept)
                    counts = [sorted(re.findall(r"# (C\d)", one)) for one in (moved.text, text)]
                    self.assertEqual(*counts)

    def test_json(self):
        moved = json.loads(migrate_text(json.dumps(yaml.safe_load(HEAD + OLD))).text)
        self.assertEqual(moved, migrate_data(yaml.safe_load(HEAD + OLD))[0])

    def test_the_old_spelling_is_refused(self):
        with self.assertRaisesRegex(ValueError, r"people\[0\]\.tax_history\.us\.returns\[0\].*life-model migrate"):
            loads(HEAD + OLD)


class TestTheRepository(unittest.TestCase):
    def test_the_guide_has_both_fields(self):
        guide = Path(__file__).resolve().parents[3] / "docs" / "migrating-specs.md"
        if not guide.is_file():
            self.skipTest("the docs are not installed")
        text = guide.read_text(encoding="utf-8")
        for name in ("prior_year_tax", "prior_year_agi", "tax_history.us.returns"):
            self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
