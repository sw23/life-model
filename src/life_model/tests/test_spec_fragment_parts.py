# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A country's builders, extractors and checks among the neutral ones: ``SpecFragment.account_builders``,
``person_builders``, ``extractors`` and ``check_points``, used by the stub country ZZ, and the U.S. pack's own.

* **Account builders.** A ZZ account kind is built by the builder its fragment registers.
* **Person builders.** Each build stage calls a fragment's builder for every person, in the builder's order; the
  ``person`` and ``job`` stages pass keyword arguments to the ``Person`` and ``Job`` being made.
* **Extractors.** Each extraction stage calls a fragment's extractor, in the extractor's order, with the person, the
  job or the spouse it writes for.
* **Check points.** A fragment's check runs where its point is, among the neutral findings of the same person, and a
  model point runs in ``validate_model``.
* **The U.S.** Its Medicare-gap warning is for a U.S.-connected person only; its findings name a field given in the
  ``us`` block by that spelling; extracting a model that does not involve the U.S. loads no U.S. config; the Roth
  conversion names are the pack's, through their legacy import path.
"""

import unittest
import warnings
from typing import ClassVar, Literal
from unittest import mock

from ..countries import default_country_as
from ..countries.us import policies as us_policies
from ..spec import fragments
from ..spec import schema as s
from ..spec.builder import build_model
from ..spec.extract import _Extractor, spec_from_model
from ..spec.validate import Finding, validate_model, validate_spec
from .stub_countries import register_stub_countries, stub_fx_config
from .test_spec_country_hooks import register_fragments, spec_with


class ZedlandBox(s.SpecModel):
    """A Zedland savings box: a ZZD bank account its fragment builds."""

    kind: Literal["zz_box"]
    id: s.Identifier | None = s.spec_field(None, description="Item id.")
    balance: float = s.spec_field(0.0, description="Opening balance.", unit="money", ge=0)


#: ``(stage, person name)`` of each ZZ person-builder call, in call order.
CALLS: list = []


def build_box(context):
    from ..account.bank import BankAccount

    return BankAccount(
        context.person, company="ZZ box", type="Savings", balance=context.account.balance, currency="ZZD"
    )


def recorder(stage: str):
    def build(context):
        CALLS.append(
            (stage, context.spec.name if context.item is None or stage == "marriage" else context.item.company)
        )

    return build


#: ``(stage, person id, item)`` of each ZZ extractor call, in call order.
EXTRACTS: list = []


def extract_recorder(stage: str):
    def extract(context):
        item = context.item
        name = getattr(item, "company", None) or getattr(item, "name", None)
        EXTRACTS.append((stage, context.pid, name))
        if stage == "accounts":
            return []
        return None

    return extract


def zz_retirement_check(checker, index, person, path):
    checker.warn(f"{path}.zedland", f"{person.name}: a Zedland note", code="zz_note")


def zz_event_check(checker, index, event, path, year):
    checker.warn(path, f"a Zedland note on {event.action} in {year}", code="zz_event_note")


def zz_model_check(model, person, path, add):
    add("warning", f"{path}.zedland", "a Zedland model note", None, "zz_model_note")


def zz_parts() -> dict:
    """The ZZ fragment's extra fields: a box account kind with its builder, a recorder at every build stage, and
    checks at three points."""
    return {
        "accounts": (ZedlandBox,),
        "account_builders": {"zz_box": build_box},
        "person_builders": {stage: recorder(stage) for stage in fragments.BUILD_STAGES},
        "extractors": {stage: extract_recorder(stage) for stage in fragments.EXTRACT_STAGES},
        "check_points": {
            "person:retirement_age": zz_retirement_check,
            "event": zz_event_check,
            "model_person:start": zz_model_check,
        },
    }


def build(spec):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_model(spec, seed=1, config=stub_fx_config())


class TestSlotsAreChecked(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def test_an_unknown_stage_or_point_is_refused(self):
        with self.assertRaisesRegex(ValueError, "person_builders names 'nowhere'"):
            fragments.SpecFragment(country="ZZ", person_builders={"nowhere": print})
        with self.assertRaisesRegex(ValueError, "check_points names 'nowhere'"):
            fragments.SpecFragment(country="ZZ", check_points={"nowhere": print})
        with self.assertRaisesRegex(TypeError, "is not callable"):
            fragments.SpecFragment(country="ZZ", check_points={"event": 1})
        with self.assertRaisesRegex(ValueError, "extractors names 'nowhere'"):
            fragments.SpecFragment(country="ZZ", extractors={"nowhere": print})
        with self.assertRaisesRegex(TypeError, r"extractors\['person'\] is not callable"):
            fragments.SpecFragment(country="ZZ", extractors={"person": 1})

    def test_an_account_builder_is_for_one_of_the_fragments_kinds(self):
        with self.assertRaisesRegex(ValueError, "a builder for account kind 'zz_box', which is not one of its"):
            fragments.SpecFragment(country="ZZ", account_builders={"zz_box": build_box})


class TestAStubUsesTheSlots(unittest.TestCase):
    def setUp(self):
        register_fragments(self, zz=zz_parts())
        CALLS.clear()
        self.addCleanup(CALLS.clear)
        EXTRACTS.clear()
        self.addCleanup(EXTRACTS.clear)

    def test_each_extraction_stage_calls_the_extractors_in_the_extractors_order(self):
        job = {"id": "work", "company": "ZZ Works", "salary_annual": 40000}
        data = spec_with({"jobs": [job], "retirement_age": 70}).model_dump(
            mode="json", by_alias=True, exclude_none=True
        )
        sam = {
            **data["people"][0],
            "id": "sam",
            "name": "Sam",
            "jobs": [],
            "accounts": [{**data["people"][0]["accounts"][0], "id": "sb"}],
        }
        data["people"].append(sam)
        data["relationships"] = {"marriages": [{"spouses": ["rae", "sam"]}]}
        spec = s.HouseholdSpec.model_validate(data)
        # The stub exchange rates are a config without a scenario file, so the economy is not compared here.
        with mock.patch.object(_Extractor, "economy", return_value=None):
            extracted = spec_from_model(build(spec))
        self.assertEqual(
            EXTRACTS,
            [
                ("policy_accounts", "rae", None),
                ("job", "rae", "ZZ Works"),
                ("work", "rae", None),
                ("accounts", "rae", None),
                ("public_pensions", "rae", None),
                ("healthcare", "rae", None),
                ("person", "rae", None),
                ("policy_accounts", "sam", None),
                ("work", "sam", None),
                ("accounts", "sam", None),
                ("public_pensions", "sam", None),
                ("healthcare", "sam", None),
                ("person", "sam", None),
                ("meta", None, None),
                ("marriage", "rae", "Sam"),
                ("widowed", "rae", None),
                ("widowed", "sam", None),
                ("household", None, None),
            ],
        )
        # Fields no fragment writes keep the spec's values.
        self.assertEqual(extracted.people[0].jobs[0].company, "ZZ Works")
        self.assertEqual(extracted.relationships.marriages[0].spouses, ("rae", "sam"))

    def test_a_country_account_kind_is_built_by_its_builder(self):
        spec = spec_with(
            {"accounts": [*spec_with().people[0].accounts, {"kind": "zz_box", "id": "box", "balance": 75}]}
        )
        box = build(spec).household.item("box")
        self.assertEqual((box.company, box.balance, box.currency), ("ZZ box", 75, "ZZD"))

    def test_each_stage_calls_the_builders_in_the_builders_order(self):
        job = {"id": "work", "company": "ZZ Works", "salary_annual": 40000}
        build(spec_with({"jobs": [job], "retirement_age": 70}))
        self.assertEqual(
            CALLS,
            [
                ("person", "Rae"),
                ("job", "ZZ Works"),
                ("work", "Rae"),
                ("plans", "Rae"),
                ("healthcare", "Rae"),
                ("public_pensions", "Rae"),
                ("policies", "Rae"),
                ("household", "Rae"),
            ],
        )

    def test_a_year_under_way_has_its_own_stage(self):
        spec = spec_with({"year_to_date": {}})
        spec.meta.start = "2026-07"
        model = build(spec)
        self.assertEqual(CALLS[-2:], [("year_to_date", "Rae"), ("household", "Rae")])
        with mock.patch.object(_Extractor, "economy", return_value=None):
            spec_from_model(model)
        self.assertIn(("year_to_date", "rae", None), EXTRACTS)

    def test_a_marriage_calls_the_marriage_stage(self):
        data = spec_with().model_dump(mode="json", by_alias=True, exclude_none=True)
        sam = {
            **data["people"][0],
            "id": "sam",
            "name": "Sam",
            "accounts": [{**data["people"][0]["accounts"][0], "id": "sb"}],
        }
        data["people"].append(sam)
        data["relationships"] = {"marriages": [{"spouses": ["rae", "sam"]}]}
        build(s.HouseholdSpec.model_validate(data))
        self.assertIn(("marriage", "Rae"), CALLS)

    def test_a_check_runs_at_its_point_among_the_neutral_findings(self):
        spec = spec_with(
            events=[{"action": "zz_grant", "person": "rae", "at": {"year": 2026, "month": 4}, "amount": 5}]
        )
        found = [(f.code, f.path) for f in validate_spec(spec, config=stub_fx_config(), include_accepted=True)]
        # The person point comes after her retirement age is checked and before her spending's 0% growth; the event
        # point after the event's own checks.
        self.assertEqual(
            found,
            [
                ("zz_note", "people[0].zedland"),
                ("zero_growth", "people[0].spending.growth_pct"),
                ("zz_event_note", "events[0]"),
            ],
        )

    def test_a_model_point_runs_in_validate_model(self):
        findings = validate_model(build(spec_with()))
        self.assertEqual(
            findings[0], Finding("warning", "person[Rae].zedland", "a Zedland model note", None, "zz_model_note")
        )


class TestTheUSChecks(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    @staticmethod
    def codes(spec) -> list[str]:
        return [f.code for f in validate_spec(spec, config=stub_fx_config(), include_assumptions=True)]

    def test_the_medicare_gap_is_for_a_us_connected_person_only(self):
        worker = {
            "age": 50,
            "birth": "1975-06",
            "retirement_age": 51,
            "jobs": [{"id": "work", "company": "ZZ Works", "salary_annual": 40000}],
        }
        self.assertNotIn("no_health_coverage", self.codes(spec_with(worker)))
        self.assertIn("no_health_coverage", self.codes(spec_with({**worker, "citizenship": ["ZZ", "US"]})))


class TestUSPaths(unittest.TestCase):
    PERSON: ClassVar[dict] = {
        "id": "ann",
        "name": "Ann",
        "age": 61,
        "birth": "1964-03",
        "retirement_age": 70,
        "spending": {"amount_annual": 50000, "growth_pct": "economy"},
        "accounts": [{"kind": "bank", "balance": 1000}],
    }

    def paths(self, person: dict) -> list[str]:
        spec = s.HouseholdSpec.model_validate({"meta": {"name": "x", "start_year": 2026}, "people": [person]})
        return [f.path for f in validate_spec(spec) if f.code == "ss_claim_too_early"]

    def test_a_finding_names_the_pension_entry(self):
        entries = [
            {"program": "ca_cpp", "statement_at_65_monthly": 0},
            {"program": "social_security", "claim_age": 60},
        ]
        self.assertEqual(
            self.paths({**self.PERSON, "public_pensions": entries}), ["people[0].public_pensions[1].claim_age"]
        )


class TestUSPackParts(unittest.TestCase):
    def test_the_roth_conversion_names_are_the_packs(self):
        from .. import policies

        for name in ("RothConversionPolicy", "convert_to_roth", "bracket_top", "conversion_room"):
            self.assertIs(getattr(policies, name), getattr(us_policies, name))
        with self.assertRaises(AttributeError):
            policies.no_such_name  # noqa: B018

    def test_extracting_a_model_without_the_us_loads_no_us_config(self):
        from .test_equal_footing import _build, household

        register_stub_countries(self, fragments=True)
        with default_country_as("ZZ"):
            model = _build(household())
            spec_from_model(model)
        self.assertFalse(model.config.loaded)
