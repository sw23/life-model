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
from ..spec.validate import validate_spec
from .spec_helpers import minimal, spec_of

STUB = Country(
    code="ZZ",
    name="Stubland",
    currency=Currency("ZZD", "Z$", 2),
    region_field="district",
    regions=frozenset({"N", "S"}),
)


class StubPension(s.SpecModel):
    """A person's standing in the Stubland pension."""

    program: Literal["stub_pension"]
    stub_years: float = s.spec_field(0.0, description="Years in Stubland.", unit="years")


class StubSavings(s.SpecModel):
    """A Stubland savings account."""

    kind: Literal["stub_savings"]
    balance: float = Field(0.0, ge=0)


class StubGrantEvent(s.EventBase):
    """A Stubland grant."""

    action: Literal["stub_grant"]
    amount: float = Field(ge=0)


class StubElection(s.ElectionBase):
    """A Stubland election."""

    election: Literal["stub_split"]


def stub_fragment(**overrides) -> fr.SpecFragment:
    fields = {
        "country": "ZZ",
        "accounts": (StubSavings,),
        "events": (StubGrantEvent,),
        "elections": (StubElection,),
        "public_pensions": (StubPension,),
    }
    return fr.SpecFragment(**{**fields, **overrides})


def stub_spec() -> dict:
    data = minimal(public_pensions=[{"program": "stub_pension", "stub_years": 15.0}])
    data["people"][0]["accounts"].append({"kind": "stub_savings", "balance": 10.0})
    data["events"] = [{"action": "stub_grant", "person": "alex", "at": {"year": 2027}, "amount": 5.0}]
    return data


def _resolve(path: str) -> None:
    """Fail unless the dotted spec path (``people[].state``) names a field of the schema."""
    models = [s.HouseholdSpec]
    for part in path.replace("[]", "").split("."):
        # an item of several models (jobs[]) has the fields of each
        found = [model.model_fields[part] for model in models if part in model.model_fields]
        if not found:
            raise KeyError(part)
        models = [model for info in found for model in _models(info.annotation)]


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
    "inherited_pretax", "inherited_roth", "pension", "annuity", "daf", "trust",
)  # fmt: skip
EVENT_ACTIONS = (
    "marry", "divorce", "retire", "change_job", "move", "buy_home", "sell_home",
    "start_rental", "end_rental", "one_time_expense",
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
        self.assertEqual((core.public_pensions, core.elections, core.block_field, core.checks), ((), (), None, ()))

    def test_the_core_has_no_country_parts(self):
        with self.assertRaisesRegex(ValueError, "core fragment"):
            fr.SpecFragment(country=None, block_field="stubland")

    def test_the_core_fragment_cannot_be_unregistered(self):
        with self.assertRaises(ValueError):
            fr.unregister_fragment(None)


class TestUSFragment(unittest.TestCase):
    def test_us_places_its_kinds_and_events_where_they_were(self):
        us = fr.fragment_for("US")
        self.assertIs(fr.fragments()[1], us)
        self.assertIs(get_country("US").spec_fragment().__class__, fr.SpecFragment)
        self.assertEqual(
            _values(us.accounts, "kind"),
            ("401k", "traditional_ira", "roth_ira", "hsa", "529", "inherited_pretax", "inherited_roth"),
        )
        self.assertEqual(_values(us.events, "action"), ("convert_to_roth", "claim_social_security", "expatriate"))
        self.assertEqual(_values(fr.union_members("accounts", "kind"), "kind")[: len(ACCOUNT_KINDS)], ACCOUNT_KINDS)
        self.assertEqual(s.EVENT_ACTIONS[: len(EVENT_ACTIONS)], EVENT_ACTIONS)
        self.assertEqual(len(s.EVENT_ACTIONS), len(set(s.EVENT_ACTIONS)))
        self.assertEqual(_values(us.public_pensions, "program"), ("social_security",))
        self.assertEqual(
            _values(us.elections, "election"),
            ("foreign_earned_income_exclusion", "nonresident_spouse_as_resident", "married_filing_separately"),
        )
        self.assertEqual(_values(us.documents, "form")[:2], ("1040", "W-2"))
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
                self.assertNotIn("stub_", json.dumps(spec.model_dump(mode="json")))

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


class TestResidence(unittest.TestCase):
    """One residence entry for every country: the packs add only their region fields."""

    def register(self, **overrides) -> None:
        register_country(STUB, test_only=True)
        self.addCleanup(unregister_country, "ZZ")
        fr.register_fragment(stub_fragment(**overrides), test_only=True)
        self.addCleanup(fr.unregister_fragment, "ZZ")

    def test_one_model_holds_every_countrys_entry(self):
        here = s.Residence.model_validate({"from": "2030-01", "country": "US", "state": "TX"})
        there = s.Residence.model_validate({"from": "2031-04", "country": "CA", "province": "ON"})
        self.assertIs(type(here), type(there))
        self.assertEqual(list(s.Residence.model_fields), ["from_", "country", "state", "province"])
        # a region is written only when set, so an entry never shows another country's field
        self.assertEqual(there.model_dump(mode="json"), {"from": "2031-04", "country": "CA", "province": "ON"})

    def test_a_country_adds_its_region_field_while_registered(self):
        with self.assertRaises(ValidationError):
            s.Residence.model_validate({"from": "2030-01", "country": "ZZ", "district": "N"})
        self.register(region_help="Only N has a tax pack.")
        spec = spec_of(minimal(residency=[{"from": "2030-01", "country": "ZZ", "district": "N"}]))
        self.assertEqual(spec.people[0].residency[0].district, "N")
        for model in (s.Residence, s.MoveEvent):
            with self.subTest(model=model.__name__):
                self.assertIn("Only N has a tax pack.", model.model_fields["district"].description)
        fr.unregister_fragment("ZZ")
        self.assertNotIn("district", s.Residence.model_fields)
        fr.register_fragment(stub_fragment(), test_only=True)  # the cleanup removes it

    def test_a_region_must_be_its_countrys_own_field(self):
        for entry in ({"country": "CA", "state": "TX"}, {"country": "US", "province": "ON"}):
            with self.subTest(entry=entry):
                found = validate_spec(minimal(residency=[{"from": "2030-01", **entry}]))
                self.assertIn(("people[0].residency[0]", "wrong_region_field"), [(f.path, f.code) for f in found])

    def test_an_unknown_country_is_a_finding(self):
        found = validate_spec(minimal(residency=[{"from": "2030-01", "country": "QQ"}]))
        self.assertIn(("people[0].residency[0].country", "unknown_country"), [(f.path, f.code) for f in found])

    def test_the_old_names_are_the_one_model_and_warn(self):
        for name in ("ResidenceEntry", "USResidence", "CAResidence"):
            with self.subTest(name=name), self.assertWarnsRegex(DeprecationWarning, f"{name}.*Residence"):
                self.assertIs(getattr(s, name), s.Residence)

    def test_the_docs_have_one_residence_section(self):
        headings = [line for line in render_markdown().splitlines() if line.startswith("## ")]
        self.assertEqual(
            [line for line in headings if line.endswith("Residence")], ["## Residence", "## PriorResidence"]
        )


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
        self.assertEqual(person.public_pensions, [StubPension(program="stub_pension", stub_years=15.0)])
        self.assertIsInstance(person.accounts[-1], StubSavings)
        self.assertIsInstance(spec.events[0], StubGrantEvent)
        self.assertEqual(s.EVENT_ACTIONS[-1], "stub_grant")
        self.assertEqual(spec_of(to_data(spec)), spec)
        assert_discriminated(self)
        # an add_account event takes the new kind too
        event = {"action": "add_account", "person": "alex", "at": {"year": 2027}, "account": {"kind": "stub_savings"}}
        self.assertIsInstance(spec_of({**minimal(), "events": [event]}).events[0].account, StubSavings)

    def test_a_spec_that_uses_none_of_it_writes_none_of_it(self):
        self.register()
        data = to_data(spec_of(minimal()))
        self.assertNotIn("public_pensions", data["people"][0])
        self.assertNotIn("tax_elections", data)

    def test_the_election_union(self):
        self.register()
        self.assertIsInstance(
            TypeAdapter(s.Election).validate_python({"election": "stub_split", "person": "a"}), StubElection
        )

    def test_json_schema_and_docs_follow_the_registry(self):
        self.register()
        schema = json_schema()
        self.assertIn("StubPension", schema["$defs"])
        self.assertIn("stub_pension", json.dumps(schema["$defs"]["Person"]["properties"]["public_pensions"]))
        docs = render_markdown()
        self.assertIn("### Stubland (ZZ)", docs)
        self.assertIn("Public pensions (`people[].public_pensions`): `stub_pension`.", docs)
        self.assertIn("Account kinds: `stub_savings`.", docs)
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
            ({"public_pensions": (s.SocialSecurity,)}, "program 'social_security' is already US's"),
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
            fr.register_fragment(stub_fragment(country="ZQ"), test_only=True)
        with self.assertRaisesRegex(ValueError, "given together"):
            stub_fragment(block_field="stubland")
        with self.assertRaisesRegex(ValueError, "no 'kind' literal"):
            stub_fragment(accounts=(StubPension,))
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
