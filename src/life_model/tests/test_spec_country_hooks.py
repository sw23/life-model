# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The spec builder's country hooks, proved with the stub countries ZZ and ZY.

Each test registers ZZ and ZY and, through the public registration API, spec fragments of its own for them
(:func:`register_fragments`): a public pension entry each (programs ``zz_flat`` and ``zy_pension``), a ZZ tax election
(``zz_flat_rate``) and events with their builders (ZZ's ``zz_grant``, paid in its month, and ZY's ``zy_register``, applied when the household is built).

* **Public pension entries.** A person's entry reaches their profile for its program's country
  (``CountryProfile.pension_inputs``) when the household is built, connecting the country; the extractor reads it
  back; a fragment check sees it.
* **Tax elections.** An election is made on the profile of the person who makes it, for its tax years; the extractor
  reads it back.
* **Country events.** A fragment's event is compiled by the builder it registers, into an engine event dated by the
  event's ``at`` or applied at once; the validator's event checks and the fragment's checks cover it.
* **Pension claims.** ``claim_public_pension`` of any registered program gives the person a ``PublicPensionClaim``
  from the event's age: ZY's ``zy_pension``, and a flat ZZ program registered here (``zz_flat``), which pays the
  ``flat_monthly`` of the person's entry a month.
"""

import unittest
import warnings
from dataclasses import replace
from typing import Literal
from unittest import mock

from ..countries import item_block, register_country, unregister_country
from ..countries.us import spec_extract as us_extract
from ..housing.home import Home
from ..insurance.public_pension import PublicPensionClaim
from ..ledger import FlowKind
from ..public_pension import PublicPensionDefaults
from ..spec import fragments, loads
from ..spec import schema as s
from ..spec.builder import build_model, canonical
from ..spec.extract import PersonExtract, _Extractor
from ..spec.validate import Finding, validate_spec
from .stub_countries import ZY_PENSION, ZZ_PENSION, register_zy, stub_fx_config, zz_country


class ZedlandPension(s.SpecModel):
    """A person's flat Zedland pension."""

    program: Literal["zz_flat"]
    flat_monthly: float = s.spec_field(0.0, description="A flat monthly amount.", unit="money/month", ge=0)


class WhylandPension(s.SpecModel):
    """A person's standing in the Whyland pension."""

    program: Literal["zy_pension"]
    residence_years_before_run: float = s.spec_field(
        0.0, description="Years lived in Whyland before the run.", unit="years", ge=0
    )


class FlatRateElection(s.ElectionBase):
    """The Zedland election to be taxed at a flat rate."""

    VALUE_FIELD = "rate_pct"

    election: Literal["zz_flat_rate"]
    rate_pct: float = s.spec_field(description="The rate.", unit="percent", ge=0)


class GrantEvent(s.EventBase):
    """A Zedland grant, paid into the person's bank."""

    action: Literal["zz_grant"]
    amount: float = s.spec_field(description="The grant.", unit="money", ge=0)


class RegisterEvent(s.EventBase):
    """Registration with Whyland, applied when the household is built: it connects Whyland to the person."""

    action: Literal["zy_register"]


class UnbuiltEvent(s.EventBase):
    """A Zedland event its fragment gives no builder."""

    action: Literal["zz_unbuilt"]


#: ``(year, month, person name, amount)`` of each grant paid.
GRANTS: list = []


def pay_grant(person, amount: float) -> None:
    GRANTS.append((person.model.year, person.model.month, person.name, amount))
    person.receive_cash(amount, source="ZZ grant", kind=FlowKind.BENEFIT, currency="ZZD")


def build_grant(context) -> list:
    """The ``zz_grant`` builder: :func:`pay_grant` in the event's month."""
    return [context.life_event(f"{context.person.name} gets a grant", pay_grant, context.person, context.event.amount)]


def build_register(context) -> None:
    """The ``zy_register`` builder: connects Whyland to the person at once."""
    context.person.connect_country("ZY")


class FlatPension(PublicPensionDefaults):
    """A ZZ program paying the claimant's ``flat_monthly`` a month, claimable from 60 to 70."""

    program = "zz_flat"
    country = "ZZ"
    currency = "ZZD"
    name = "ZZ flat pension"
    earliest_claim_age = 60.0
    latest_claim_age = 70.0

    def benefit(self, claim) -> float:
        return claim.person.profile("ZZ").pension_inputs[self.program].flat_monthly


ZZ_FLAT = FlatPension()


#: The most ``flat_monthly`` and a ``zz_grant`` may be before the ZZ check below reports them.
FLAT_LIMIT = 1_000.0


def check_zedland(spec, config) -> list:
    """The ZZ fragment's check: a flat amount or a grant above :data:`FLAT_LIMIT` is an error."""
    findings = [
        Finding("error", f"people[{i}].public_pensions[{k}].flat_monthly", "too much", code="zz_flat_too_high")
        for i, person in enumerate(spec.people)
        for k, entry in enumerate(person.public_pensions)
        if entry.program == "zz_flat" and entry.flat_monthly > FLAT_LIMIT
    ]
    findings += [
        Finding("error", f"events[{i}].amount", "too much", code="zz_grant_too_high")
        for i, event in enumerate(spec.events)
        if isinstance(event, GrantEvent) and event.amount > FLAT_LIMIT
    ]
    return findings


def register_fragments(case: unittest.TestCase, *, zz: dict | None = None, zy: dict | None = None) -> None:
    """Register ZZ and ZY, each with a test fragment (its account kinds, its pension entry, and ``zz`` / ``zy``'s extra
    ``SpecFragment`` fields), until ``case`` cleans up."""
    register_country(replace(zz_country(), public_pensions=(ZZ_PENSION, ZZ_FLAT)), test_only=True)
    case.addCleanup(unregister_country, "ZZ")
    register_zy(case)
    zz_fields = {
        "account_kinds": ("zz_tfsa",),
        "public_pensions": (ZedlandPension,),
        "elections": (FlatRateElection,),
        "events": (GrantEvent, UnbuiltEvent),
        "event_builders": {"zz_grant": build_grant},
        "checks": (check_zedland,),
    }
    zy_fields = {
        "account_kinds": ("zy_rrsp",),
        "public_pensions": (WhylandPension,),
        "events": (RegisterEvent,),
        "event_builders": {"zy_register": build_register},
    }
    for country, extra in (("ZZ", {**zz_fields, **(zz or {})}), ("ZY", {**zy_fields, **(zy or {})})):
        fragments.register_fragment(fragments.SpecFragment(country=country, **extra), test_only=True)
        case.addCleanup(fragments.unregister_fragment, country)


SPEC = """
meta: {name: hooks, start_year: 2026, end_year: 2027}
people:
  - id: rae
    name: Rae
    age: 64
    birth: '1962-01'
    retirement_age: 60
    residency: [{country: ZZ}]
    spending: {amount_annual: 6000, growth_pct: 0}
    accounts:
      - {kind: bank, id: bank, company: ZZ Bank, balance: 50000, interest_pct: 0, currency: ZZD}
"""


#: Entries for the two programs.
FLAT = {"program": "zz_flat", "flat_monthly": 100}
WHYLAND = {"program": "zy_pension", "residence_years_before_run": 12}


def spec_with(person: dict | None = None, events: list | None = None, elections: list | None = None):
    """:data:`SPEC` with ``person`` merged into its person and ``events`` and ``elections`` added."""
    data = loads(SPEC).model_dump(mode="json", by_alias=True, exclude_none=True)
    data["people"][0].update(person or {})
    if events:
        data["events"] = events
    if elections:
        data["tax_elections"] = elections
    return s.HouseholdSpec.model_validate(data)


def build(spec):
    """The model of ``spec`` (validated, with the stub exchange rates and strict checks)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(spec, seed=1, config=stub_fx_config())
    model.checks = "strict"
    return model


def errors(spec) -> list[str]:
    """The error codes of ``spec`` validated against the config :func:`build` uses."""
    return [f.code for f in validate_spec(spec, config=stub_fx_config()) if f.level == "error"]


class ZedlandJob(s.SpecModel):
    """A test block on a job: ``jobs[].zedland``."""

    union_member: bool = False


class TestCountryBlocksOnItems(unittest.TestCase):
    def setUp(self):
        register_fragments(self, zz={"block_field": "zedland", "item_blocks": {"Job": ZedlandJob, "Home": ZedlandJob}})

    def test_a_block_on_a_job_reaches_the_job_and_round_trips(self):
        job = {"id": "work", "company": "ZZ Works", "salary_annual": 40000, "zedland": {"union_member": True}}
        spec = spec_with({"jobs": [job], "retirement_age": 70})
        self.assertEqual(errors(spec), [])
        model = build(spec)
        work = next(a for a in model.agents if getattr(a, "spec_id", None) == "work")
        self.assertEqual(item_block(work, "ZZ"), ZedlandJob(union_member=True))
        self.assertIsNone(item_block(work, "ZY"))
        (extracted,), _ids = _Extractor(model).jobs(model.household.people["rae"])
        self.assertEqual(extracted.zedland, ZedlandJob(union_member=True))

    def test_an_item_without_a_block_writes_nothing(self):
        spec = spec_with(
            {"jobs": [{"id": "work", "company": "ZZ Works", "salary_annual": 40000}], "retirement_age": 70}
        )
        self.assertNotIn("zedland", spec.model_dump(mode="json")["people"][0]["jobs"][0])

    def test_item_blocks_need_the_block_field(self):
        with self.assertRaisesRegex(ValueError, "item_blocks and block_field must be given together"):
            fragments.SpecFragment(country="ZY", item_blocks={"Job": ZedlandJob})


class TestACountryBlockOnARegisteredAccount(unittest.TestCase):
    def test_the_block_is_written_back_as_it_is_now(self):
        """The block an account was built with is written back, or what the country's ``account`` extractor gives instead."""
        now: dict = {}
        blocks = {"block_field": "zedland", "item_blocks": {"RegisteredAccount": ZedlandJob}}
        register_fragments(self, zz={**blocks, "extractors": {"account": lambda extract: now}})
        tfsa = {"kind": "zz_tfsa", "country": "ZZ", "id": "tfsa", "balance": 0, "growth_pct": 0}
        tfsa["zedland"] = {"union_member": True}
        model = build(spec_with({"accounts": [*spec_with().people[0].accounts, tfsa]}))
        (written,) = _Extractor(model).registered_accounts(model.household.people["rae"])
        self.assertEqual(written.zedland, ZedlandJob(union_member=True))
        now["zedland"] = ZedlandJob(union_member=False)
        (written,) = _Extractor(model).registered_accounts(model.household.people["rae"])
        self.assertEqual(written.zedland, ZedlandJob(union_member=False))


class TestACountryBlockOnAPurchase(unittest.TestCase):
    def test_a_block_on_a_purchase_is_there_when_it_is_paid(self):
        """The transfer tax at closing reads the buyer's standing."""
        register_fragments(self, zz={"block_field": "zedland", "item_blocks": {"BuyHomeEvent": ZedlandJob}})
        home = {"kind": "home", "id": "flat", "purchase_price": 20000, "expenses": {}}
        event = {"action": "buy_home", "person": "rae", "at": {"year": 2026}, "home": home, "down_payment": 20000}
        spec = spec_with(events=[{**event, "zedland": {"union_member": True}}])
        self.assertEqual(errors(spec), [])
        model, seen = build(spec), []
        buy = Home.buy

        def spy(home, purchase):
            seen.append(item_block(purchase, "ZZ"))
            buy(home, purchase)

        with mock.patch.object(Home, "buy", spy):
            model.step()
        self.assertEqual(seen, [ZedlandJob(union_member=True)])


class TestPublicPensionEntries(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    def test_each_entry_reaches_its_countrys_profile(self):
        spec = spec_with({"public_pensions": [FLAT, WHYLAND]})
        self.assertEqual(errors(spec), [])
        rae = build(spec).household.people["rae"]
        self.assertEqual(rae.profile("ZZ").pension_inputs, {"zz_flat": ZedlandPension(**FLAT)})
        self.assertEqual(rae.profile("ZY").pension_inputs, {"zy_pension": WhylandPension(**WHYLAND)})

    def test_an_entry_connects_its_country(self):
        rae = build(spec_with({"public_pensions": [WHYLAND]})).household.people["rae"]
        self.assertEqual(list(rae.profiles), ["ZZ", "ZY"])
        self.assertEqual(rae.profile("ZZ").pension_inputs, {})
        self.assertNotIn("ZY", build(spec_with()).household.people["rae"].profiles)

    def test_the_extractor_reads_the_entries_back_in_canonical_order(self):
        # The extractor's entries (the whole spec's economy is the test's ad hoc exchange-rate scenario).
        spec = spec_with({"public_pensions": [WHYLAND, FLAT]})
        model = build(spec)
        entries = _Extractor(model).public_pensions(model.household.people["rae"])
        self.assertEqual([entry.program for entry in entries], ["zz_flat", "zy_pension"])
        self.assertEqual(entries, canonical(spec).people[0].public_pensions)

    def test_a_program_takes_one_entry(self):
        with self.assertRaisesRegex(ValueError, "public_pensions has two zz_flat entries"):
            spec_with({"public_pensions": [FLAT, FLAT]})

    def test_a_fragment_check_sees_an_entry(self):
        def flat(amount: float) -> list[str]:
            return errors(spec_with({"public_pensions": [{**FLAT, "flat_monthly": amount}]}))

        self.assertIn("zz_flat_too_high", flat(FLAT_LIMIT + 1))
        self.assertNotIn("zz_flat_too_high", flat(FLAT_LIMIT))


class TestTaxElections(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    @staticmethod
    def elect(rate: float, **years) -> dict:
        return {"election": "zz_flat_rate", "person": "rae", "rate_pct": rate, **years}

    def test_an_election_is_in_effect_for_its_years(self):
        spec = spec_with(elections=[self.elect(20, **{"from": 2028}), self.elect(15, until=2026)])
        self.assertEqual(errors(spec), [])
        model = build(spec)
        profile = model.household.people["rae"].profile("ZZ")
        chosen = [profile.election("zz_flat_rate", year) for year in (2025, 2026, 2027, 2028, 2060)]
        self.assertEqual(chosen, [15, 15, None, 20, 20])

    def test_the_extractor_reads_the_elections_back(self):
        spec = spec_with(elections=[self.elect(20, **{"from": 2028}), self.elect(15, until=2026)])
        model = build(spec)
        found = _Extractor(model)
        found.assign_person_ids([model.household.people["rae"]])
        self.assertEqual(found.tax_elections([model.household.people["rae"]]), canonical(spec).tax_elections)

    def test_an_election_for_years_already_elected_is_an_error(self):
        both = [self.elect(15, until=2027), self.elect(20, **{"from": 2027})]
        self.assertEqual(errors(spec_with(elections=both)), ["duplicate_election"])
        profile = build(spec_with()).household.people["rae"].profile("ZZ")
        profile.elect("zz_flat_rate", 15, last_year=2027)
        with self.assertRaisesRegex(ValueError, "already made the 'zz_flat_rate' election"):
            profile.elect("zz_flat_rate", 20, first_year=2027)

    def test_an_election_names_a_person_and_ends_after_it_starts(self):
        self.assertEqual(errors(spec_with(elections=[{**self.elect(1), "person": "sam"}])), ["unknown_reference"])
        with self.assertRaisesRegex(ValueError, r"until \(2026\) is before from \(2027\)"):
            spec_with(elections=[self.elect(1, until=2026, **{"from": 2027})])


class TestCountryEvents(unittest.TestCase):
    def setUp(self):
        register_fragments(self)
        GRANTS.clear()
        self.addCleanup(GRANTS.clear)

    def grant(self, **changes) -> dict:
        return {"action": "zz_grant", "person": "rae", "at": {"year": 2026, "month": 4}, "amount": 500, **changes}

    def test_an_event_runs_in_its_month(self):
        spec = spec_with(events=[self.grant()])
        self.assertEqual(errors(spec), [])
        model = build(spec)
        (life_event,) = model.household.life_events.life_events
        self.assertEqual((life_event.year, life_event.month, life_event.name), (2026, 4, "Rae gets a grant"))
        self.assertIs(life_event.spec_source, spec.events[0])
        bank = model.household.item("bank")
        model.run()
        self.assertEqual(GRANTS, [(2026, 4, "Rae", 500.0)])
        without = build(spec_with())
        without.run()
        self.assertAlmostEqual(bank.balance - without.household.item("bank").balance, 500.0, places=6)

    def test_the_events_name_and_timing_are_the_specs(self):
        event = self.grant(name="Seed money", at={"age": 65})
        (life_event,) = build(spec_with(events=[event])).household.life_events.life_events
        self.assertEqual((life_event.year, life_event.month, life_event.name), (2027, 1, "Seed money"))

    def test_an_event_applied_at_once(self):
        model = build(spec_with(events=[{"action": "zy_register", "person": "rae", "at": {"year": 2026}}]))
        self.assertIn("ZY", model.household.people["rae"].profiles)
        self.assertIsNone(model.household.life_events)
        (record,) = model.household_build_time_events
        self.assertEqual(record["event"].action, "zy_register")

    def test_the_extractor_reads_the_events_back(self):
        spec = spec_with(events=[self.grant(), {"action": "zy_register", "person": "rae", "at": {"year": 2027}}])
        self.assertEqual(_Extractor(build(spec)).events(), canonical(spec).events)

    def test_an_event_without_a_builder_is_refused_at_build(self):
        spec = spec_with(events=[{"action": "zz_unbuilt", "person": "rae", "at": {"year": 2026}}])
        with self.assertRaisesRegex(NotImplementedError, "'zz_unbuilt'.*event_builders"):
            build(spec)

    def test_a_builder_must_be_for_one_of_the_fragments_events(self):
        with self.assertRaisesRegex(ValueError, "a builder for 'zz_grant', which is not one of its events"):
            fragments.SpecFragment(country="ZY", events=(RegisterEvent,), event_builders={"zz_grant": build_grant})

    def test_the_validator_checks_a_country_event(self):
        found = errors(spec_with(events=[self.grant(person="nobody", at={"year": 2025}, amount=FLAT_LIMIT + 1)]))
        for code in ("unknown_reference", "event_before_start", "zz_grant_too_high"):
            self.assertIn(code, found)


class TestPensionClaims(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    @staticmethod
    def claim(program: str, at: dict) -> dict:
        return {"action": "claim_public_pension", "person": "rae", "program": program, "at": at}

    def test_a_claim_on_a_registered_program_pays_from_its_age(self):
        spec = spec_with({"public_pensions": [FLAT]}, [self.claim("zz_flat", {"age": 65})])
        self.assertEqual(errors(spec), [])
        model = build(spec)
        claim = model.household.people["rae"].public_pension("zz_flat")
        self.assertIsInstance(claim, PublicPensionClaim)
        self.assertEqual((claim.claim_age, claim.claim_period), (65, (2027, 1)))
        model.run()
        without = build(spec_with({"public_pensions": [FLAT]}))
        without.run()
        bank = model.household.item("bank").balance - without.household.item("bank").balance
        self.assertAlmostEqual(bank, 12 * 100.0, places=6)  # January to December 2027

    def test_each_country_s_program_resolves(self):
        spec = spec_with(events=[self.claim("zy_pension", {"year": 2028}), self.claim("zz_pension", {"age": 64})])
        self.assertEqual(errors(spec), [])
        rae = build(spec).household.people["rae"]
        self.assertEqual(
            {p: c.pension for p, c in rae.public_pension_claims.items()},
            {"zy_pension": ZY_PENSION, "zz_pension": ZZ_PENSION},
        )
        self.assertEqual(
            (rae.public_pension("zy_pension").claim_age, rae.public_pension("zz_pension").claim_age), (66, 64)
        )

    def test_an_unknown_program_is_an_error(self):
        self.assertIn("unknown_public_pension", errors(spec_with(events=[self.claim("zq_pension", {"age": 65})])))

    def test_a_claim_age_the_program_refuses_is_an_error_and_fails_the_build(self):
        """The validator refuses it from the program's claim ages; built without the checks, the claim raises."""
        spec = spec_with(events=[self.claim("zy_pension", {"year": 2026})])
        self.assertIn("claim_age_out_of_range", errors(spec))
        refused = self.assertRaisesRegex(ValueError, "ZY pension can be claimed from age 65.0 to 70.0, not 64")
        with refused, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            build_model(spec, seed=1, config=stub_fx_config(), check=False)

    def test_the_extractor_reads_the_claim_back(self):
        spec = spec_with({"public_pensions": [FLAT]}, [self.claim("zz_flat", {"age": 65})])
        extractor = _Extractor(build(spec))
        self.assertEqual(extractor.events(), canonical(spec).events)
        rae = extractor.model.household.people["rae"]
        self.assertIsNone(us_extract.social_security(PersonExtract(extractor, rae, "rae")))


if __name__ == "__main__":
    unittest.main()
