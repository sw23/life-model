# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Spec fragments: the schema is assembled from each country pack's fragment."""

import json
import unittest
from typing import Literal, get_args

from pydantic import Field, TypeAdapter, ValidationError

from ..countries import Country, UnknownCountryError, get_country, register_country, unregister_country
from ..currency import Currency
from ..spec import EXAMPLES, json_schema, load_example
from ..spec import fragments as fr
from ..spec import schema as s
from ..spec.docs import render_markdown
from ..spec.io import to_data
from .spec_helpers import minimal, spec_of

STUB = Country(
    code="ZZ",
    name="Stubland",
    currency=Currency("ZZD", "Z$", 2),
    region_field="district",
    regions=frozenset({"N", "S"}),
)


class StubResidence(s.SpecModel):
    """A Stubland residence entry."""

    country: Literal["ZZ"]
    district: Literal["N", "S"]


class StubBlock(s.SpecModel):
    """Stubland fields of a person."""

    stub_room: float = s.spec_field(0.0, description="Unused stub room.", unit="money")


class StubSavings(s.SpecModel):
    """A Stubland savings account."""

    kind: Literal["stub_savings"]
    balance: float = Field(0.0, ge=0)


class StubGrantEvent(s.EventBase):
    """A Stubland grant."""

    action: Literal["stub_grant"]
    amount: float = Field(ge=0)


class StubElection(s.SpecModel):
    """A Stubland election."""

    election: Literal["stub_split"]


def stub_fragment(**overrides) -> fr.SpecFragment:
    fields = {
        "country": "ZZ",
        "residence": StubResidence,
        "person_block": StubBlock,
        "block_field": "stubland",
        "accounts": (StubSavings,),
        "events": (StubGrantEvent,),
        "elections": (StubElection,),
    }
    return fr.SpecFragment(**{**fields, **overrides})


def stub_spec() -> dict:
    data = minimal(stubland={"stub_room": 1500.0})
    data["people"][0]["accounts"].append({"kind": "stub_savings", "balance": 10.0})
    data["events"] = [{"action": "stub_grant", "person": "alex", "at": {"year": 2027}, "amount": 5.0}]
    return data


def _resolve(path: str) -> None:
    """Fail unless the dotted spec path (``people[].state``) names a field of the schema."""
    model = s.HouseholdSpec
    parts = path.replace("[]", "").split(".")
    for index, part in enumerate(parts):
        info = model.model_fields[part]  # KeyError: not a field
        if index < len(parts) - 1:
            model = next(_models(info.annotation))


def _models(annotation):
    if isinstance(annotation, type) and issubclass(annotation, s.SpecModel):
        yield annotation
    for arg in get_args(annotation):
        yield from _models(arg)


def assert_discriminated(case: unittest.TestCase) -> None:
    """The published schema discriminates the assembled unions (``kind`` / ``action``)."""
    defs = json_schema()["$defs"]
    case.assertEqual(defs["AddAccountEvent"]["properties"]["account"]["discriminator"]["propertyName"], "kind")
    case.assertEqual(defs["Person"]["properties"]["accounts"]["items"]["discriminator"]["propertyName"], "kind")
    events = json_schema()["properties"]["events"]["items"]
    case.assertEqual(events["discriminator"]["propertyName"], "action")
    case.assertEqual(s.AddAccountEvent.model_fields["account"].discriminator, "kind")


class TestUSFragment(unittest.TestCase):
    def test_us_registers_todays_unions_first(self):
        us = fr.fragments()[0]
        self.assertEqual(us.country, "US")
        self.assertIs(fr.fragment_for("US"), us)
        self.assertIs(get_country("US").spec_fragment().__class__, fr.SpecFragment)
        self.assertEqual(
            [m.__name__ for m in us.accounts][:4],
            ["BankAccount", "CashReserveAccount", "FixedIncomeAccount", "BrokerageAccount"],
        )
        us_actions = tuple(action for model in us.events for action in fr.discriminator_values(model, "action"))
        self.assertEqual(s.EVENT_ACTIONS[: len(us_actions)], us_actions)  # the U.S. events first, in schema order
        self.assertEqual(us_actions[0], "marry")
        self.assertEqual(us_actions[-2:], ("disability", "expatriate"))
        self.assertEqual(len(s.EVENT_ACTIONS), len(set(s.EVENT_ACTIONS)))
        self.assertEqual((us.block_field, us.person_block.__name__), ("us", "USPerson"))
        self.assertIs(us.residence, s.USResidence)  # the U.S. residence entry

    def test_assembled_unions_keep_their_discriminators(self):
        assert_discriminated(self)

    def test_legacy_fields_name_schema_fields(self):
        for path in fr.fragment_for("US").legacy_fields:
            with self.subTest(path=path):
                _resolve(path)

    def test_examples_validate_and_dump_unchanged(self):
        for name in EXAMPLES:
            with self.subTest(name=name):
                spec = load_example(name)
                self.assertEqual(spec_of(to_data(spec)), spec)
                self.assertNotIn("stubland", json.dumps(spec.model_dump(mode="json")))

    def test_production_registration_closes_after_load(self):
        load_example("single_renter")
        self.assertTrue(fr.registration_closed())
        register_country(STUB, test_only=True)
        self.addCleanup(unregister_country, "ZZ")
        with self.assertRaisesRegex(fr.FragmentRegistrationError, "registration closed"):
            fr.register_fragment(stub_fragment())
        self.assertIsNone(fr.fragment_for("ZZ"))

    def test_us_fragment_cannot_be_unregistered(self):
        with self.assertRaises(ValueError):
            fr.unregister_fragment("US")


class TestStubFragment(unittest.TestCase):
    """A test-only country adds a person block, an account kind, an event and an election."""

    def setUp(self):
        self.schema_before = json_schema()
        self.docs_before = render_markdown()
        register_country(STUB, test_only=True)
        self.addCleanup(unregister_country, "ZZ")

    def register(self, **overrides) -> None:
        fr.register_fragment(stub_fragment(**overrides), test_only=True)
        self.addCleanup(lambda: fr.fragment_for("ZZ") is not None and fr.unregister_fragment("ZZ"))

    def test_spec_without_the_fragment_rejects_its_fields(self):
        with self.assertRaises(ValidationError):
            spec_of(stub_spec())

    def test_fragment_adds_fields_without_editing_the_schema(self):
        self.register()
        self.assertEqual([f.country for f in fr.fragments()], ["US", "CA", "ZZ"])
        spec = spec_of(stub_spec())
        person = spec.people[0]
        self.assertEqual(person.stubland, StubBlock(stub_room=1500.0))
        self.assertIsInstance(person.accounts[-1], StubSavings)
        self.assertIsInstance(spec.events[0], StubGrantEvent)
        self.assertEqual(s.EVENT_ACTIONS[-1], "stub_grant")
        self.assertEqual(spec_of(to_data(spec)), spec)
        assert_discriminated(self)
        # an add_account event takes the new kind too
        event = {"action": "add_account", "person": "alex", "at": {"year": 2027}, "account": {"kind": "stub_savings"}}
        self.assertIsInstance(spec_of({**minimal(), "events": [event]}).events[0].account, StubSavings)

    def test_unused_block_is_not_serialized(self):
        self.register()
        spec = spec_of(minimal())
        self.assertIsNone(spec.people[0].stubland)
        self.assertNotIn("stubland", spec.people[0].model_dump(mode="json"))

    def test_residence_and_election_unions(self):
        self.register()
        self.assertEqual(TypeAdapter(s.Residence).validate_python({"country": "ZZ", "district": "N"}).district, "N")
        self.assertIsInstance(TypeAdapter(s.Election).validate_python({"election": "stub_split"}), StubElection)

    def test_json_schema_and_docs_follow_the_registry(self):
        self.register()
        schema = json_schema()
        self.assertIn("StubBlock", schema["$defs"])
        self.assertIn("stubland", schema["$defs"]["Person"]["properties"])
        docs = render_markdown()
        self.assertIn("### Stubland (ZZ)", docs)
        self.assertIn("Person block: `people[].stubland` ([StubBlock](#stubblock)).", docs)
        self.assertIn("Account kinds: `stub_savings`.", docs)
        self.assertIn("## StubResidence", docs)  # held by no field, still documented
        self.assertIn("## StubElection", docs)

    def test_unregistering_restores_the_schema(self):
        self.register()
        fr.unregister_fragment("ZZ")
        self.assertEqual(json_schema(), self.schema_before)
        self.assertEqual(render_markdown(), self.docs_before)
        self.assertNotIn("stub_grant", s.EVENT_ACTIONS)
        with self.assertRaises(ValidationError):
            spec_of(stub_spec())

    def test_collisions_are_refused_and_leave_the_schema_alone(self):
        for overrides, message in (
            ({"accounts": (s.BankAccount,)}, "kind 'bank' is already US's"),
            ({"events": (s.MoveEvent,)}, "action 'move' is already US's"),
            ({"block_field": "state"}, "already a Person field"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(fr.FragmentRegistrationError, message):
                    self.register(**overrides)
                self.assertIsNone(fr.fragment_for("ZZ"))
                self.assertEqual(json_schema(), self.schema_before)
        self.register()
        with self.assertRaisesRegex(fr.FragmentRegistrationError, "already has a spec fragment"):
            fr.register_fragment(stub_fragment(), test_only=True)

    def test_fragment_shapes_are_checked(self):
        with self.assertRaisesRegex(UnknownCountryError, "ZQ"):
            fr.register_fragment(stub_fragment(country="ZQ", residence=None), test_only=True)
        with self.assertRaisesRegex(ValueError, "Literal\\['ZY'\\]"):
            stub_fragment(country="ZY")
        with self.assertRaisesRegex(ValueError, "given together"):
            stub_fragment(block_field=None)
        with self.assertRaisesRegex(ValueError, "no 'kind' literal"):
            stub_fragment(accounts=(StubBlock,))


if __name__ == "__main__":
    unittest.main()
