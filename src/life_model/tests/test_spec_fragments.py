# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Spec fragments: the schema is assembled from the core fragment and each country pack's fragment."""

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


#: The account kinds and event actions of the core and U.S. fragments, in assembled order.
ACCOUNT_KINDS = (
    "bank", "cash_reserve", "fixed_income", "brokerage", "401k", "traditional_ira", "roth_ira", "hsa", "529",
    "inherited_pretax", "pension", "annuity", "daf", "trust",
)  # fmt: skip
EVENT_ACTIONS = (
    "marry", "divorce", "retire", "change_job", "move", "buy_home", "sell_home", "one_time_expense",
    "recurring_expense", "change_spending", "add_account", "reserve_cash", "contribute", "stop_contribution",
    "change_contribution", "convert_to_roth", "claim_social_security", "claim_public_pension", "die", "refinance",
    "renew_mortgage", "pay_mortgage_at_maturity", "prepay_mortgage", "heloc_draw", "draw_bridge", "repay_bridge",
    "disability", "expatriate",
)  # fmt: skip


def _values(models, key: str) -> tuple:
    return tuple(value for model in models for value in fr.discriminator_values(model, key))


class TestCoreFragment(unittest.TestCase):
    def test_the_core_registers_the_shared_kinds_and_events_first(self):
        core = fr.fragments()[0]
        self.assertIsNone(core.country)
        self.assertIs(fr.fragment_for(None), core)
        self.assertEqual(
            _values(core.accounts, "kind"),
            ("bank", "cash_reserve", "fixed_income", "brokerage", "pension", "annuity", "daf", "trust"),
        )
        self.assertEqual(_values(core.events, "action")[:2], ("marry", "divorce"))
        self.assertIn("move", _values(core.events, "action"))
        self.assertEqual((core.residence, core.person_block, core.block_field, core.checks), (None, None, None, ()))

    def test_the_core_has_no_country_parts(self):
        with self.assertRaisesRegex(ValueError, "core fragment"):
            fr.SpecFragment(country=None, person_block=StubBlock, block_field="stubland")

    def test_the_core_fragment_cannot_be_unregistered(self):
        with self.assertRaises(ValueError):
            fr.unregister_fragment(None)


class TestUSFragment(unittest.TestCase):
    def test_us_places_its_kinds_and_events_where_they_were(self):
        us = fr.fragment_for("US")
        self.assertIs(fr.fragments()[1], us)
        self.assertIs(get_country("US").spec_fragment().__class__, fr.SpecFragment)
        self.assertEqual(
            _values(us.accounts, "kind"), ("401k", "traditional_ira", "roth_ira", "hsa", "529", "inherited_pretax")
        )
        self.assertEqual(_values(us.events, "action"), ("convert_to_roth", "claim_social_security", "expatriate"))
        self.assertEqual(_values(fr.union_members("accounts", "kind"), "kind")[: len(ACCOUNT_KINDS)], ACCOUNT_KINDS)
        self.assertEqual(s.EVENT_ACTIONS[: len(EVENT_ACTIONS)], EVENT_ACTIONS)
        self.assertEqual(len(s.EVENT_ACTIONS), len(set(s.EVENT_ACTIONS)))
        self.assertEqual((us.block_field, us.person_block.__name__), ("us", "USPerson"))
        self.assertEqual(us.residence.__name__, "USResidence")  # the U.S. residence entry, defined in the pack
        self.assertEqual(us.residence.__module__, "life_model.countries.us.spec")
        self.assertIs(s.USResidence, us.residence)
        from ..spec.schema import USResidence

        self.assertIs(USResidence, us.residence)
        with self.assertRaises(AttributeError):
            s.NoSuchResidence  # noqa: B018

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
        self.assertEqual([f.country for f in fr.fragments()], [None, "US", "CA", "ZZ"])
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
            ({"accounts": (s.BankAccount,)}, "kind 'bank' is already the core fragment's"),
            ({"accounts": (s.RothIRA,)}, "kind 'roth_ira' is already US's"),
            ({"events": (s.MoveEvent,)}, "action 'move' is already the core fragment's"),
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
        with self.assertRaisesRegex(ValueError, "not one of its models"):
            stub_fragment(after={"bank": "stub_savings"})
        with self.assertRaisesRegex(ValueError, "must follow another"):
            stub_fragment(after={"stub_savings": "stub_savings"})

    def test_a_fragment_places_its_models_after_another_fragments(self):
        self.register(after={"stub_savings": "brokerage", "stub_grant": "marry"})
        kinds = _values(fr.union_members("accounts", "kind"), "kind")
        self.assertEqual(kinds[kinds.index("brokerage") + 1], "stub_savings")
        self.assertEqual(s.EVENT_ACTIONS[:2], ("marry", "stub_grant"))
        self.assertIsInstance(spec_of(stub_spec()).events[0], StubGrantEvent)

    def test_a_placement_after_an_unknown_model_is_refused(self):
        with self.assertRaisesRegex(fr.FragmentRegistrationError, "no model before it has"):
            self.register(after={"stub_savings": "no_such_kind"})
        self.assertIsNone(fr.fragment_for("ZZ"))
        self.assertEqual(json_schema(), self.schema_before)


if __name__ == "__main__":
    unittest.main()
