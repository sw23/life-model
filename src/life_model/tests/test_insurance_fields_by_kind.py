# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Each kind of insurance policy in a household spec has only the fields a run reads (``people[].insurance[]``), and a file that
has the others, under ``spec_version`` 1 or 2, is migrated."""

import copy
import unittest

from .. import api
from ..insurance.coverage import HealthCoverage, InsuranceType, LongTermCareCoverage
from ..insurance.general_insurance import Insurance
from ..people.person import Person
from ..spec import HouseholdSpec, SpecValidationError, build_model, loads, spec_from_model, to_data
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from ..spec.validate import validate_spec
from .spec_helpers import minimal

GENERAL = ("umbrella", "auto", "home", "renters", "flood", "earthquake")

#: The policies of a household as an earlier file has them, and as they are now.
OLD = [
    {"kind": "health", "premium_annual": 1200, "coverage_amount": 1000000, "deductible": 500, "oop_max_annual": 5000},
    {"kind": "ltc", "premium_annual": 3000, "coverage_amount": 60000, "deductible": 100, "max_claims_per_year": 2},
    {"kind": "disability", "premium_annual": 600, "coverage_amount": 0, "deductible": 0, "benefit_pct": 60},
    *(
        {"kind": kind, "premium_annual": 180, "coverage_amount": 30000, "deductible": 500, "max_claims_per_year": 3}
        for kind in GENERAL
    ),
]
NEW = [
    {"kind": "health", "premium_annual": 1200, "deductible": 500, "oop_max_annual": 5000},
    {"kind": "ltc", "premium_annual": 3000, "benefit_annual": 60000, "deductible": 100, "max_claims_per_year": 2},
    {"kind": "disability", "premium_annual": 600, "benefit_pct": 60},
    *({"kind": kind, "premium_annual": 180} for kind in GENERAL),
]


def _household(policies: list, version: int = 2) -> dict:
    data = minimal(insurance=copy.deepcopy(policies))
    if version == 1:
        data["people"][0]["state"] = "CA"
    else:
        data["people"][0]["residency"] = [{"state": "CA"}]
    return {"spec_version": version, **data}


def _policies(model) -> dict[str, Insurance]:
    found = [agent for agent in model.agents if isinstance(agent, Insurance)]
    return {policy.insurance_type.name: policy for policy in found}


class TestFieldsOfEachKind(unittest.TestCase):
    def test_what_each_kind_takes(self):
        self.assertEqual([f.code for f in validate_spec(_household(NEW)) if f.level == "error"], [])
        kept = {"deductible": ("health", "ltc"), "max_claims_per_year": ("ltc",), "benefit_annual": ("ltc",)}
        for policy in NEW:
            for name, kinds in kept.items():
                data = _household([{**policy, name: 1}])
                with self.subTest(kind=policy["kind"], field=name):
                    refused = any(f.level == "error" and name in f"{f.path} {f.message}" for f in validate_spec(data))
                    self.assertEqual(refused, policy["kind"] not in kinds)

    def test_a_long_term_care_policy_says_its_yearly_benefit(self):
        policy = {"kind": "ltc", "premium_annual": 3000}
        found = [f for f in validate_spec(_household([policy])) if f.level == "error"]
        self.assertEqual(
            [(f.code, f.path) for f in found], [("schema.missing", "people[0].insurance[0].benefit_annual")]
        )

    def test_the_policies_built_and_saved_again(self):
        model = build_model(HouseholdSpec.model_validate(_household(NEW)))
        built = _policies(model)
        self.assertEqual(built["LONG_TERM_CARE"].coverage_amount, 60000)
        self.assertEqual(built["LONG_TERM_CARE"].deductible, 100)
        self.assertEqual(built["LONG_TERM_CARE"].max_claims_per_year, 2)
        self.assertEqual(built["HEALTH"].deductible, 500)
        written = to_data(spec_from_model(model))["people"][0]["insurance"]
        self.assertEqual(sorted(written, key=str), sorted(NEW, key=str))

    def test_a_policy_built_in_python_is_saved_with_the_fields_of_its_kind(self):
        model = build_model(HouseholdSpec.model_validate(_household([])))
        alex = next(agent for agent in model.agents if isinstance(agent, Person))
        Insurance(
            alex, InsuranceType.AUTO, "Example Mutual", premium_annual=900, coverage_amount=40000, deductible=1000
        )
        care = LongTermCareCoverage(benefit_growth_pct=3)
        Insurance(alex, care, "Example Mutual", premium_annual=900, coverage_amount=50000)
        Insurance(alex, HealthCoverage(coinsurance_pct=20), "Example Mutual", 900, 1000000, deductible=700)
        written = {policy.kind: policy for policy in spec_from_model(model).people[0].insurance}
        self.assertNotIn("deductible", type(written["auto"]).model_fields)
        self.assertEqual(written["ltc"].benefit_annual, 50000)
        self.assertEqual(written["health"].deductible, 700)


class TestMigration(unittest.TestCase):
    def test_both_formats(self):
        for version in (1, 2):
            with self.subTest(version=version):
                migrated, changes = migrate_data(_household(OLD, version))
                self.assertEqual(migrated, _household(NEW))
                said = {change.old: change.new for change in changes}
                where = "people[0].insurance"
                self.assertEqual(said[f"{where}[1].coverage_amount"], f"{where}[1].benefit_annual")
                self.assertEqual(said[f"{where}[0].coverage_amount"], "dropped: it sets nothing on health insurance")
                self.assertEqual(said[f"{where}[2].deductible"], "dropped: it sets nothing on disability insurance")
                self.assertEqual(
                    said[f"{where}[3].max_claims_per_year"], "dropped: it sets nothing on umbrella insurance"
                )

    def test_the_same_result(self):
        ran = [api.run(data, seed=1) for data in (migrate_data(_household(OLD, 1))[0], _household(NEW))]
        self.assertTrue(ran[0].model_frame.equals(ran[1].model_frame))

    def test_a_file_that_is_not_migrated(self):
        for policy in (OLD[0], OLD[1], {"kind": "auto", "premium_annual": 900, "max_claims_per_year": 1}):
            with self.subTest(policy["kind"]):
                self.assertIn("life-model migrate", outdated(_household([policy])))
                with self.assertRaisesRegex(SpecValidationError, "life-model migrate"):
                    api.run(_household([policy]))
        self.assertIsNone(outdated(_household(NEW)))

    def test_comments_stay(self):
        text = """\
spec_version: 2
meta: {name: test, start_year: 2026, end_year: 2028}
people:
  - id: pat
    name: Pat
    age: 60
    retirement_age: 65
    spending: {amount_annual: 30000}
    insurance:
      - kind: ltc
        premium_annual: 3000
        coverage_amount: 60000  # a year, from the policy
      - {kind: auto, premium_annual: 900, coverage_amount: 1000, deductible: 500}  # the van
"""
        migrated = migrate_text(text)
        self.assertTrue(migrated.comments_kept)
        self.assertIn("benefit_annual: 60000  # a year, from the policy", migrated.text)
        self.assertIn("{kind: auto, premium_annual: 900}  # the van", migrated.text)
        loads(migrated.text)

    def test_a_policy_that_gives_both_names(self):
        policy = {"kind": "ltc", "premium_annual": 3000, "coverage_amount": 60000, "benefit_annual": 50000}
        with self.assertRaisesRegex(MigrationError, "benefit_annual is given"):
            migrate_data(_household([policy]))


if __name__ == "__main__":
    unittest.main()
