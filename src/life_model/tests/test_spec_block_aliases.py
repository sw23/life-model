# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Person fields a country's person block also takes: ``people[].us.social_security`` is
``people[].social_security``."""

import copy
import unittest
from typing import Literal

from ..countries import Country, register_country, unregister_country
from ..currency import Currency
from ..spec import EXAMPLES, build_model, load_example, spec_from_model, validate_spec
from ..spec import fragments as fr
from ..spec import schema as s
from ..spec.docs import render_markdown
from ..spec.io import dumps, loads, to_data
from .spec_helpers import minimal, spec_of

#: The U.S. person fields the ``us`` block takes.
US_ALIASES = (
    "widowed_year",
    "estimated_payments",
    "social_security",
    "healthcare",
    "self_employment",
    "roth_conversion",
)


def _namespaced(data: dict, person: int, *names: str) -> dict:
    """``data`` with the person's ``names`` moved under ``us``."""
    data = copy.deepcopy(data)
    entry = data["people"][person]
    block = entry.setdefault("us", {})
    for name in names:
        block[name] = entry.pop(name)
    return data


class TestTheUSBlockSpelling(unittest.TestCase):
    def setUp(self):
        self.top = to_data(load_example("retiree_couple"))
        self.namespaced = _namespaced(self.top, 0, "social_security", "healthcare")

    def test_the_us_fragment_lists_its_person_fields(self):
        us = fr.fragment_for("US")
        self.assertEqual(us.block_aliases, US_ALIASES)
        for name in US_ALIASES:
            with self.subTest(name=name):
                self.assertTrue(fr.holds_legacy_field(us, name))
                self.assertEqual(us.person_block.model_fields[name].annotation, s.Person.model_fields[name].annotation)
                self.assertEqual(
                    us.person_block.model_fields[name].description, s.Person.model_fields[name].description
                )

    def test_both_spellings_give_the_same_person(self):
        top, namespaced = spec_of(self.top), spec_of(self.namespaced)
        for name in ("social_security", "healthcare"):
            self.assertEqual(getattr(namespaced.people[0], name), getattr(top.people[0], name))
        self.assertIsNone(namespaced.people[0].us)  # nothing else was in the block
        self.assertEqual(validate_spec(namespaced), validate_spec(top))

    def test_a_dump_keeps_each_spelling(self):
        text = dumps(spec_of(self.namespaced))
        self.assertEqual(to_data(loads(text)), self.namespaced)
        self.assertEqual(dumps(loads(text)), text)
        self.assertEqual(
            dumps(loads(dumps(spec_of(self.namespaced), "json")), "json"), dumps(spec_of(self.namespaced), "json")
        )
        self.assertEqual(to_data(spec_of(self.top)), self.top)

    def test_a_dump_orders_the_block_and_the_person_by_the_schema(self):
        data = _namespaced(self.top, 0, "healthcare", "social_security")
        data["people"][0]["us"] = {"feie": True, **data["people"][0]["us"]}
        out = to_data(spec_of(data))["people"][0]
        self.assertEqual(list(out["us"]), ["social_security", "healthcare", "feie"])
        self.assertEqual(list(out)[-1], "us")
        self.assertNotIn("social_security", out)

    def test_other_block_fields_stay_in_the_block(self):
        data = _namespaced(self.top, 0, "social_security")
        data["people"][0]["us"]["feie"] = True
        person = spec_of(data).people[0]
        self.assertTrue(person.us.feie)
        self.assertIsNone(person.us.social_security)
        self.assertIsNotNone(person.social_security)

    def test_giving_a_field_both_ways_is_an_error(self):
        data = copy.deepcopy(self.namespaced)
        data["people"][0]["social_security"] = data["people"][0]["us"]["social_security"]
        (finding,) = validate_spec(data)
        self.assertEqual(
            (finding.level, finding.code, finding.path), ("error", "schema.duplicate_country_field", "people[0]")
        )
        self.assertIn("social_security is given twice", finding.message)

    def test_every_us_field_takes_the_block_spelling(self):
        values = {
            "widowed_year": 2024,
            "estimated_payments": {"quarterly": 1000},
            "social_security": {"pia_override_monthly": 2000, "claim_age": 67},
            "healthcare": {"medical_costs": True},
            "self_employment": {"business": "Shop", "net_profit_annual": 30000},
            "roth_conversion": {"amount_annual": 10000},
        }
        for name, value in values.items():
            with self.subTest(name=name):
                top = spec_of(minimal(**{name: value}))
                namespaced = spec_of(minimal(us={name: value}))
                self.assertEqual(getattr(namespaced.people[0], name), getattr(top.people[0], name))
                self.assertEqual(to_data(namespaced)["people"][0]["us"], {name: to_data(top)["people"][0][name]})

    def test_the_built_household_is_the_same_and_extracts_at_the_top_level(self):
        top = spec_of(self.top)
        namespaced = spec_of(self.namespaced)
        a, b = build_model(top), build_model(namespaced)
        a.run()
        b.run()
        self.assertTrue(a.datacollector.get_model_vars_dataframe().equals(b.datacollector.get_model_vars_dataframe()))
        self.assertEqual(dumps(spec_from_model(build_model(namespaced))), dumps(spec_from_model(build_model(top))))
        self.assertNotIn("us", to_data(spec_from_model(build_model(namespaced)))["people"][0])

    def test_examples_dump_unchanged(self):
        for name in EXAMPLES:
            with self.subTest(name=name):
                spec = load_example(name)
                self.assertEqual(to_data(spec_of(to_data(spec))), to_data(spec))

    def test_the_docs_show_the_block_spelling_as_canonical(self):
        text = render_markdown()
        self.assertIn("`people[].us.social_security`", text)
        self.assertIn("Legacy placement of `us.social_security`", text)

    def test_the_healthcare_block_is_neutral_with_us_switches(self):
        us = fr.fragment_for("US")
        self.assertNotIn("people[].healthcare", us.legacy_fields)
        self.assertIn("people[].healthcare.medicare", us.legacy_fields)
        self.assertIn("people[].healthcare.medicaid", us.legacy_fields)
        text = render_markdown()
        healthcare = text.split("\n## Healthcare\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("| `medical_costs_annual` | number (optional) | money/year |", healthcare)
        self.assertNotIn("Legacy placement of `us.healthcare`", text)
        self.assertIn("Also accepted: `people[].us.healthcare` for `people[].healthcare`", text)
        (fields,) = [line for line in text.splitlines() if line.startswith("- Person fields: `people[].us.")]
        self.assertNotIn("healthcare", fields)


STUB = Country(code="ZZ", name="Stubland", currency=Currency("ZZD", "Z$", 2))


class StubPerson(s.SpecModel):
    """Stubland fields of a person."""

    _OMIT_WHEN_NONE = ("savings_policy",)

    savings_policy: s.SavingsPolicy | None = s.spec_field(None, description="The person's savings policy.")
    stub_room: float = s.spec_field(0.0, description="Unused stub room.", unit="money")


class StubElection(s.SpecModel):
    election: Literal["stub_split"]


def _fragment(**overrides) -> fr.SpecFragment:
    fields = {
        "country": "ZZ",
        "person_block": StubPerson,
        "block_field": "stubland",
        "legacy_fields": ("people[].savings_policy",),
        "block_aliases": ("savings_policy",),
    }
    return fr.SpecFragment(**{**fields, **overrides})


class TestAnyCountryCanAliasAPersonField(unittest.TestCase):
    def setUp(self):
        self.schema_before = s.json_schema()
        register_country(STUB, test_only=True)
        self.addCleanup(unregister_country, "ZZ")

    def register(self, **overrides) -> None:
        fr.register_fragment(_fragment(**overrides), test_only=True)
        self.addCleanup(lambda: fr.fragment_for("ZZ") is not None and fr.unregister_fragment("ZZ"))

    def test_a_stub_block_takes_a_person_field(self):
        self.register()
        policy = {"cash_floor": 5000, "sweep_to": "bank"}
        spec = spec_of(minimal(stubland={"savings_policy": policy, "stub_room": 3.0}))
        person = spec.people[0]
        self.assertEqual(person.savings_policy, spec_of(minimal(savings_policy=policy)).people[0].savings_policy)
        self.assertEqual((person.stubland.savings_policy, person.stubland.stub_room), (None, 3.0))
        self.assertEqual(to_data(spec)["people"][0]["stubland"], {"savings_policy": policy, "stub_room": 3.0})

    def test_the_fragment_shape_is_checked(self):
        with self.assertRaisesRegex(ValueError, "not a field of its person block"):
            _fragment(block_aliases=("spending",))
        with self.assertRaisesRegex(ValueError, "not one of its legacy fields"):
            _fragment(legacy_fields=())

    def test_an_alias_must_match_a_free_person_field(self):
        for overrides, message in (
            (
                {
                    "person_block": _block("social_security", s.SocialSecurity),
                    "legacy_fields": ("people[].social_security",),
                    "block_aliases": ("social_security",),
                },
                "'people\\[\\].social_security' is already US's",
            ),
            ({"person_block": _block("savings_policy", s.Spending)}, "another type"),
            (
                {
                    "person_block": _block("not_a_field", s.Spending),
                    "legacy_fields": ("people[].not_a_field",),
                    "block_aliases": ("not_a_field",),
                },
                "not a Person field",
            ),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(fr.FragmentRegistrationError, message):
                    self.register(**overrides)
                self.assertIsNone(fr.fragment_for("ZZ"))
                self.assertEqual(s.json_schema(), self.schema_before)


def _block(name: str, model: type) -> type:
    """A stub person block with one optional field ``name`` of type ``model``."""
    return type(
        "StubAliasBlock",
        (s.SpecModel,),
        {"__annotations__": {name: model | None}, name: s.spec_field(None, description="A stub field.")},
    )
