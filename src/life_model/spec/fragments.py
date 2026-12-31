# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Spec fragments: the parts of the household spec the core and each country pack contribute.

The core fragment (:mod:`life_model.spec.core_fragment`, ``country`` None) registers the account kinds and events
every country shares. A pack describes its own part of the spec as a :class:`SpecFragment`:

* its region field: every country's residences are the one ``schema.Residence`` (``{from: 2031-04, country: US,
  state: NY}``, an item of ``people[].residency``), to which the schema adds the region field of each country with a
  fragment (``Country.region_field``), as it does to the ``move`` event. ``region_help`` says what a spec writer should know about the codes;
* ``public_pensions``: a person's entry for each of its public pension programs that needs one (models discriminated
  on ``program``, the program's code), an item of ``people[].public_pensions``. The builder gives an entry to the
  person's profile for the country (``CountryProfile.pension_inputs``), where the pack reads it;
* ``item_blocks``: its blocks on neutral items, ``{schema model name: block model}`` (``{"Job": ..., "BuyHomeEvent":
  ...}``), each the field ``<block_field>`` of that model (``jobs[].canada``; one on ``Home`` is also in a
  ``buy_home`` event's ``home``), written only when set. The builder delivers an item's block to the agent
  built from it (``agent.country_blocks[<country>]``, read with :func:`life_model.countries.item_block`) and the
  extractor writes it back. A block on ``BuyHomeEvent`` goes to the home's purchase (``item_block(home.purchase, cc)``),
  before it is paid. One on ``TaxHistory`` (``people[].tax_history.canada``: what a person's returns from before the run leave) is
  for no agent: the country's ``policies`` builder reads it from the spec person, and its ``tax_history`` extractor writes it;
* ``accounts``: its account kinds (models discriminated on ``kind``);
* ``account_kinds``: the codes of its registered account kinds (``Country.account_kinds``) written with the
  generic ``{kind: <code>, country: <cc>}`` entry (``schema.RegisteredAccount``);
* ``events``: its events (models discriminated on ``action``, subclasses of ``EventBase``);
* ``event_builders``: the builder of each of its events, by action: called with a
  :class:`~life_model.spec.events.FragmentEventContext` when the household is built, it returns the engine's
  ``LifeEvent`` objects that carry the event out (none when it applies the event at once), so the neutral builder
  never names a country's events;
* ``elections``: its tax elections (models discriminated on ``election``, subclasses of ``schema.ElectionBase``), items
  of the household's ``tax_elections``. The builder records each on the profile of the person who makes it, for its
  tax years (``CountryProfile.elect``), where the pack asks for it (``CountryProfile.election``);
* ``after``: where some of its accounts and events go in the assembled unions: by kind or action, the kind or
  action each directly follows (another fragment's, or one of its own placed before it); the others follow
  everything assembled before them;
* ``documents``: the tax documents its people file or receive (models discriminated on ``form``), items of a year's
  ``actuals.<year>.documents``, which its reconciler (``Country.reconciler``) compares with the simulated year;
* ``legacy_fields``: the spec paths of its fields that live at the top level or on a neutral model (the U.S. fields
  that predate the country packs). The docs list them in the country's section and show the money units of the fields and of the models under them in the country's currency.
  One fragment keeps a path: a fragment repeating another's is refused;
* ``fields``: the fields of the neutral models that its rules read and not every country's do, each a :class:`CountryField`: a
  term of its own law (which is then one of its ``legacy_fields`` too), some values of a field, or a fact that people in any
  country have. The validator says of each that is given for a person or an item it does not belong to that it is not used;
* ``account_builders``: the builder of each of its account kinds, by kind: called with a
  :class:`~life_model.spec.builder.AccountBuild` when the builder reaches the account, it returns the account agent,
  so the neutral builder never names a country's account classes;
* ``person_builders``: its builders of the parts of a person it owns, by build stage (:data:`BUILD_STAGES`): each is
  called with a :class:`~life_model.spec.builder.PersonBuild` for every person, in people order, at that stage of
  the builder's fixed order (the ``job`` and ``insurance`` stages return extra keyword arguments of the ``Job`` or
  ``Insurance`` being made; the others build or attach what they need);
* ``extractors``: the inverse of ``person_builders``, by extraction stage (:data:`EXTRACT_STAGES`): each is called
  with a :class:`~life_model.spec.extract.PersonExtract` when :func:`life_model.spec.spec_from_model` reads a model
  back into a spec, and returns the fields of the country's parts it writes (extra fields of the ``Meta``, ``Job``,
  ``GeneralInsurance``, ``BrokerageAccount``, ``RegisteredAccount``, ``Healthcare``, ``TaxHistory``, ``Person`` or ``Marriage`` being written, the person's account entries of
  the country's kinds, or the events that have nothing left to do), so the neutral extractor never names a country's fields;
* ``checks``: the country's own validator checks, each ``(spec, config) -> findings``, run by
  :func:`life_model.spec.validate.validate_spec` after the neutral checks;
* ``check_points``: its validator checks that run among the neutral ones, by check point (:data:`CHECK_POINTS`), so
  their findings come where the household's other findings about the same person, event or year are;
* ``warning_codes``: the codes of the warnings that those checks give, for ``meta.accepted_warnings``.

:mod:`life_model.spec.schema` builds the ``Account``, ``Event``, ``Election`` and
``PublicPension`` unions and the region fields from :func:`fragments`: the core fragment first, then the countries' in
registration order of the known countries, each model placed by ``after`` when it names one, so the schema is
deterministic. A built-in pack supplies its fragment through ``Country.spec_fragment`` (a zero-argument
callable), which the schema loads at import. A test registers a stub country's fragment with
``register_fragment(fragment, test_only=True)``, which reassembles the schema, and removes it with
:func:`unregister_fragment`. Production registration closes at the first :func:`life_model.spec.load`.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

from ..countries import get_country, is_test_only, known_countries

__all__ = [
    "BUILD_STAGES",
    "CHECK_POINTS",
    "EXTRACT_STAGES",
    "FIELD_READ_FOR",
    "CountryField",
    "FragmentRegistrationError",
    "SpecFragment",
    "account_builder",
    "account_country",
    "check_point_functions",
    "close_registration",
    "discriminator_values",
    "event_account_fields",
    "event_builder",
    "extractor_functions",
    "fragment_for",
    "fragments",
    "generation",
    "load_pack_fragments",
    "on_change",
    "owner_of",
    "person_builder_functions",
    "region_field",
    "region_fields",
    "region_values",
    "register_fragment",
    "registration_closed",
    "union_members",
    "unregister_fragment",
]


class FragmentRegistrationError(RuntimeError):
    """A fragment that cannot be registered (closed registry, duplicate country or discriminator value)."""


#: The stages of the household builder a fragment's ``person_builders`` run at, in the builder's order, with what
#: each builds (:class:`~life_model.spec.builder.PersonBuild` says what the builder passes):
#:
#: * ``person``: before the person's ``Person`` is made; returns extra ``Person`` keyword arguments;
#: * ``job``: before the ``Job`` of each of the person's ``jobs[]`` is made (``item``: the spec job); returns extra
#:   ``Job`` keyword arguments;
#: * ``work``: after every person's jobs, before the accounts that name a job: the person's other work;
#: * ``insurance``: before the ``Insurance`` of each of the person's non-life policies is made (``item``: the spec
#:   policy); returns extra ``Insurance`` keyword arguments;
#: * ``plans``: after every person's insurance: plans attached to the person's jobs;
#: * ``healthcare``: after the person's medical costs, before their long-term care;
#: * ``public_pensions``: after the claims applied when the household is built are resolved (``claims``); a builder
#:   removes the claims it builds, and the builder makes a ``PublicPensionClaim`` for each claim left;
#: * ``policies``: after the person's contribution plans and savings sweep;
#: * ``marriage``: when the person marries, at the start or by an event (``spouse``; ``item``: the spec's marriage,
#:   its ``relationships.marriages`` entry or its ``marry`` event).
BUILD_STAGES = (
    "person",
    "job",
    "work",
    "insurance",
    "plans",
    "healthcare",
    "public_pensions",
    "policies",
    "marriage",
)

#: The stages of the extractor (:func:`life_model.spec.spec_from_model`) a fragment's ``extractors`` run at, in the
#: extractor's order, with what each returns (:class:`~life_model.spec.extract.PersonExtract` says what the extractor
#: passes; each function's answer is merged in fragment order):
#:
#: * ``meta``: extra ``Meta`` fields (``person`` is None);
#: * ``policy_accounts``: the accounts the country's standing policies of the person reference, which are given ids
#:   after the accounts the neutral policies reference;
#: * ``job``: extra ``Job`` fields of each of the person's jobs written to ``jobs[]`` (``item``: the job);
#: * ``work``: the person's other work, entries of ``jobs[]`` written after the W-2 jobs;
#: * ``accounts``: the person's account entries of the country's kinds (sorted with the others by kind);
#: * ``account``: extra fields of each of the person's brokerage and registered accounts (``item``: the account); they
#:   replace what the extractor has, the country's block the account was built with included;
#: * ``insurance``: extra fields of each of the person's non-life policies (``item``: the policy);
#: * ``healthcare``: extra ``Healthcare`` fields (the block is written when any field is set);
#: * ``public_pensions``: the person's ``public_pensions`` entries for the country's programs (a country without one
#:   writes back the entries the person's profile holds);
#: * ``tax_history``: the country's block of the person's ``TaxHistory`` (which is written when any country has one);
#: * ``person``: extra ``Person`` fields;
#: * ``marriage``: extra ``Marriage`` fields of a married couple (``item``: the spouse);
#: * ``household``: extra fields of the household itself (``person`` is None; ``people``: the people written);
#: * ``events``: the events still to come (``household.events``) that by now do nothing, on an account that has changed, say,
#:   which are left out (``person`` is None; ``household``: the whole spec written). Called last, for a household saved during
#:   a run with events to come.
EXTRACT_STAGES = (
    "meta",
    "policy_accounts",
    "job",
    "work",
    "accounts",
    "account",
    "insurance",
    "healthcare",
    "public_pensions",
    "tax_history",
    "person",
    "marriage",
    "household",
    "events",
)

#: The places in the validator where a fragment's ``check_points`` run, in run order, with what each function is
#: called with. A spec point's function gets the validator's checker (``spec``, ``config``, ``start``, ``end``,
#: ``people``, ``error()``, ``warn()`` and its helpers) first; a model point's gets the arguments listed.
#:
#: * ``run:countries``: after the country and currency codes are checked (``checker``);
#: * ``person:retirement_age``: each person, after their retirement age is checked (``checker, index, person,
#:   path``);
#: * ``person:policies``: each person, after their contribution plans and savings sweep (``checker, index, person,
#:   path``);
#: * ``person:pensions``: each person, after their annuities and pensions (``checker, index, person, path``);
#: * ``event``: each event, after the checks of its kind (``checker, index, event, path, year``; ``year`` is the year
#:   it resolves to, or None);
#: * ``run:growth``: after the growth checks (``checker``);
#: * ``run:children``: after the child-cost checks (``checker``);
#: * ``model_person:start``: each person of a built model, first (``model, person, path, add``; ``add(level, path,
#:   message, fix=None, code="invalid")`` records a finding);
#: * ``model_person:retirement_age``: each person of a built model, after their retirement age (``model, person,
#:   path, add``);
#: * ``model_job:salary``: each job of a built model, after its salary (``model, job, path, add``).
CHECK_POINTS = (
    "run:countries",
    "person:retirement_age",
    "person:policies",
    "person:pensions",
    "event",
    "run:growth",
    "run:children",
    "model_person:start",
    "model_person:retirement_age",
    "model_job:salary",
)


#: For whom or what a country reads one of its ``fields`` (:attr:`CountryField.read_for`):
#:
#: * ``item``: an item in the country: the job, account, loan, policy or home that has the field (the home of a mortgage, of a
#:   purchase and of a refinance), by its ``country``, or where its owner lives when they get it;
#: * ``resident``: somebody who lives in the country at some time in the run (of a field of the household, anybody);
#: * ``taxed``: somebody it taxes on all their income, or is the spouse of: they live there at some time in the run or, for a
#:   country that taxes its citizens abroad, are its citizen;
#: * ``tied``: the same, or somebody who has, or whose spouse has, a job, an account or another item there.
FIELD_READ_FOR = ("item", "resident", "taxed", "tied")


@dataclass(frozen=True)
class CountryField:
    """A field of the neutral models, or some of its values, that a country's rules read and not every country's do.

    Given for a person or an item that no country reading it is for, the field changes nothing: the validator warns
    (``unused_field``), or refuses it with the code :attr:`refused`."""

    #: Its spec path (``"people[].jobs[].sstb"``). One of ``accounts``, ``jobs`` or ``housing`` is also that field of the item an
    #: event creates (``events[].account``, ``new_job``, ``home``).
    path: str
    #: One of :data:`FIELD_READ_FOR`; None for a field that other checks of the country hold to it.
    read_for: str | None
    #: The values that are the country's; empty for all but the default.
    values: tuple[str, ...] = ()
    #: Whether the field is a term of the country's own law, one of its :attr:`SpecFragment.legacy_fields`. False: a fact people in
    #: any country have, whose meaning is each country's.
    own: bool = True
    #: What the model does where the field is not read (a sentence for the finding), and what to do about it.
    otherwise: str = ""
    fix: str = "leave it out."
    #: The code of the error, for a term that would give a wrong result where it is not the country's to read; None: a warning.
    refused: str | None = None

    def __post_init__(self) -> None:
        if self.read_for is not None and self.read_for not in FIELD_READ_FOR:
            raise ValueError(f"{self.path}: read_for {self.read_for!r} is not one of {FIELD_READ_FOR}")


@dataclass(frozen=True)
class SpecFragment:
    """One country's part of the household spec, or the core part every country shares (``country`` None)."""

    #: ISO 3166-1 alpha-2 code of a registered country; None for the core fragment.
    country: str | None
    #: What a spec writer should know about the country's region codes, added to the description of the region field
    #: the schema gives ``Residence``, ``Person`` and ``MoveEvent`` (which regions have a tax pack, a default).
    region_help: str | None = None
    #: The field name of the country's blocks on neutral items (``"canada"``); given when ``item_blocks`` is.
    block_field: str | None = None
    #: Blocks on neutral items: ``{schema model name: block model}``, each placed at ``<block_field>`` of that model.
    item_blocks: Mapping[str, type[BaseModel]] = field(default_factory=dict, hash=False)
    #: Account kind models, each with a ``kind`` literal.
    accounts: tuple[type[BaseModel], ...] = ()
    #: Codes of the country's registered account kinds that use the generic ``RegisteredAccount`` entry.
    account_kinds: tuple[str, ...] = ()
    #: Event models, each with an ``action`` literal.
    events: tuple[type[BaseModel], ...] = ()
    #: The builder of each of ``events``, by action: ``(FragmentEventContext) -> LifeEvents`` (see the module
    #: docstring). An event without one is refused when the household is built.
    event_builders: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict, hash=False)
    #: The fields of ``events`` that name accounts by id, by action (``{"fhsa_transfer": ("account", "to")}``). On a day
    #: that an ``add_account`` event opens the account, such an event fires after it; one dated before it is an error.
    event_accounts: Mapping[str, tuple[str, ...]] = field(default_factory=dict, hash=False)
    #: Election models, each with an ``election`` literal.
    elections: tuple[type[BaseModel], ...] = ()
    #: Public pension entry models, each with a ``program`` literal.
    public_pensions: tuple[type[BaseModel], ...] = ()
    #: Tax document models, each with a ``form`` literal.
    documents: tuple[type[BaseModel], ...] = ()
    #: Where some of ``accounts`` and ``events`` go in the assembled unions: each key is the kind or action of one of
    #: them, and its value the kind or action it directly follows (another fragment's model, or one of this
    #: fragment's placed before it). A model not named here follows everything assembled before it.
    after: Mapping[str, str] = field(default_factory=dict, hash=False)
    #: Spec paths of the country's fields at the top level or on a neutral model (``"meta.default_state"``).
    legacy_fields: tuple[str, ...] = ()
    #: The fields of the neutral models that the country's rules read and not every country's do. Those that are its ``own`` are
    #: ``legacy_fields`` without being repeated there.
    fields: tuple[CountryField, ...] = ()
    #: The builder of each of ``accounts``' kinds, by kind: ``(AccountBuild) -> account agent`` (see the module
    #: docstring). An account of a kind without one is refused when the household is built.
    account_builders: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict, hash=False)
    #: Builders of the parts of a person the country owns, by build stage (:data:`BUILD_STAGES`):
    #: ``(PersonBuild) -> extra keyword arguments or None``.
    person_builders: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict, hash=False)
    #: Extractors of the parts of a household the country owns, by extraction stage (:data:`EXTRACT_STAGES`):
    #: ``(PersonExtract) -> extra fields, account entries or None``.
    extractors: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict, hash=False)
    #: The country's own validator checks: each is called with the spec and its ``FinancialConfig`` and returns
    #: ``life_model.spec.validate.Finding`` objects (it should return none for a spec that does not involve the
    #: country, and be cheap then).
    checks: tuple[Callable[[Any, Any], Any], ...] = ()
    #: The country's validator checks that run among the neutral ones, by check point (:data:`CHECK_POINTS`, which
    #: says what each is called with); each records its findings (``checker.error``, ``checker.warn`` or ``add``) and
    #: should be cheap for a spec or model that does not involve the country.
    check_points: Mapping[str, Callable[..., Any]] = field(default_factory=dict, hash=False)
    #: The codes of the warnings that ``checks`` and ``check_points`` give, which ``meta.accepted_warnings`` can name
    #: beside the validator's own (``life_model.spec.validate.WARNING_CODES``).
    warning_codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.country is None and (self.region_help, self.block_field) != (None, None):
            raise ValueError("the core fragment has no regions or country blocks")
        if bool(self.item_blocks) != (self.block_field is not None):
            raise ValueError(f"fragment {self.country}: item_blocks and block_field must be given together")
        object.__setattr__(self, "item_blocks", MappingProxyType(dict(self.item_blocks)))
        for name in (
            "accounts",
            "account_kinds",
            "events",
            "elections",
            "public_pensions",
            "documents",
            "legacy_fields",
            "fields",
            "checks",
            "warning_codes",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        # (The country's block on a model is one of its ``item_blocks``.)
        block = f".{self.block_field}"
        own = (one.path for one in self.fields if one.own and not one.values and not one.path.endswith(block))
        object.__setattr__(self, "legacy_fields", tuple(dict.fromkeys((*self.legacy_fields, *own))))
        for name in ("event_builders", "account_builders", "person_builders", "extractors", "check_points"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(self, "after", MappingProxyType(dict(self.after)))
        named = {action: tuple(fields) for action, fields in self.event_accounts.items()}
        object.__setattr__(self, "event_accounts", MappingProxyType(named))
        kinds = {value for model in self.accounts for value in discriminator_values(model, "kind")}
        for kind, build in self.account_builders.items():
            if kind not in kinds:
                raise ValueError(
                    f"fragment {self.country}: a builder for account kind {kind!r}, which is not one of its"
                )
            if not callable(build):
                raise TypeError(f"fragment {self.country}: the builder for account kind {kind!r} is not callable")
        for names, slot, known in (
            (self.person_builders, "person_builders", BUILD_STAGES),
            (self.extractors, "extractors", EXTRACT_STAGES),
            (self.check_points, "check_points", CHECK_POINTS),
        ):
            for name, fn in names.items():
                if name not in known:
                    raise ValueError(f"fragment {self.country}: {slot} names {name!r}, not one of {known}")
                if not callable(fn):
                    raise TypeError(f"fragment {self.country}: {slot}[{name!r}] is not callable")
        placeable = {value for model in self.accounts for value in discriminator_values(model, "kind")}
        placeable |= {value for model in self.events for value in discriminator_values(model, "action")}
        for value, anchor in self.after.items():
            if value not in placeable:
                raise ValueError(f"fragment {self.country}: 'after' places {value!r}, which is not one of its models")
            if not isinstance(anchor, str) or not anchor or anchor == value:
                raise ValueError(f"fragment {self.country}: {value!r} must follow another kind or action")
        actions = {value for model in self.events for value in discriminator_values(model, "action")}
        for action, build in self.event_builders.items():
            if action not in actions:
                raise ValueError(f"fragment {self.country}: a builder for {action!r}, which is not one of its events")
            if not callable(build):
                raise TypeError(f"fragment {self.country}: the builder for {action!r} is not callable")
        for action, fields in self.event_accounts.items():
            model = next((m for m in self.events if action in discriminator_values(m, "action")), None)
            if model is None:
                raise ValueError(
                    f"fragment {self.country}: event_accounts names {action!r}, which is not one of its events"
                )
            for name in fields:
                if name not in model.model_fields:
                    raise ValueError(f"fragment {self.country}: {action!r} has no field {name!r} to name an account")
        for models, key in (
            (self.accounts, "kind"),
            (self.events, "action"),
            (self.elections, "election"),
            (self.public_pensions, "program"),
            (self.documents, "form"),
        ):
            for model in models:
                if not discriminator_values(model, key):
                    raise ValueError(f"fragment {self.country}: {model.__name__} has no {key!r} literal")
        literal = {value for model in self.accounts for value in discriminator_values(model, "kind")}
        for code in self.account_kinds:
            if not isinstance(code, str) or not code:
                raise ValueError(f"fragment {self.country}: account kind codes must be non-empty strings, got {code!r}")
            if code in literal or self.account_kinds.count(code) > 1:
                raise ValueError(f"fragment {self.country}: account kind {code!r} is given twice")


def discriminator_values(model: type[BaseModel], key: str) -> tuple[Any, ...]:
    """The literal values of ``model``'s discriminator field ``key`` (empty when it is not a literal)."""
    info = model.model_fields.get(key)
    if info is None or get_origin(info.annotation) is not Literal:
        return ()
    return get_args(info.annotation)


def owner_of(model: type[BaseModel], slot: str) -> "SpecFragment | None":
    """The fragment whose ``slot`` (``elections``, ``public_pensions``, ``documents``) holds the spec model ``model``."""
    return next((fragment for fragment in fragments() if model in getattr(fragment, slot)), None)


def account_country(item: Any) -> str | None:
    """The country whose law the kind of the spec account ``item`` is (a U.S. ``401k``: ``SpecFragment.accounts``), and so the country it
    is in without saying so. None for an account of a kind every country has, for a generic registered account, whose entry
    names its country, and for anything else."""
    owner = owner_of(type(item), "accounts")
    return None if owner is None else owner.country


def item_block_description(fragment: SpecFragment, model_name: str) -> str:
    """The description of the fragment's block on items of the schema model ``model_name``."""
    country = get_country(fragment.country)
    what = "purchase" if model_name == "BuyHomeEvent" else re.sub(r"(?<=[a-z])(?=[A-Z])", " ", model_name).lower()
    return f"{country.name} ({country.code}) fields of this {what}."


def region_field(country: str) -> str | None:
    """The name of ``country``'s region field in the spec (``"state"``), or None for a country without regions."""
    return get_country(country).region_field


def region_fields() -> tuple[str, ...]:
    """Every registered country fragment's region field name, in fragment order, without repeats."""
    names = (region_field(fragment.country) for fragment in fragments() if fragment.country is not None)
    return tuple(dict.fromkeys(name for name in names if name is not None))


def region_values(item: BaseModel) -> dict[str, str]:
    """The region fields set on a spec residence or move event (``{"state": "CA"}``)."""
    return {name: value for name in region_fields() if (value := getattr(item, name, None)) is not None}


_FRAGMENTS: dict[str | None, SpecFragment] = {}
_TEST_ONLY: set[str] = set()
_CLOSED = False
_ASSEMBLERS: list[Callable[[], None]] = []
_GENERATION = 0


def fragments() -> tuple[SpecFragment, ...]:
    """Every registered fragment: the core fragment first, then the countries' in registration order of the known
    countries."""
    order = {country.code: index for index, country in enumerate(known_countries())}
    return tuple(
        sorted(_FRAGMENTS.values(), key=lambda f: -1 if f.country is None else order.get(f.country, len(order)))
    )


def fragment_for(country: str | None) -> SpecFragment | None:
    """The registered fragment of ``country`` (the core fragment for None), or None."""
    return _FRAGMENTS.get(country)


def union_members(attr: str, key: str) -> list[type[BaseModel]]:
    """The models of every fragment's ``attr`` (``"accounts"``, ``"events"``) in assembled order: fragment by
    fragment, each model right after the ``key`` value its fragment's ``after`` names, else after everything before
    it.

    Raises:
        FragmentRegistrationError: a model is to follow a value no model placed before it has.
    """
    members: list[type[BaseModel]] = []
    for fragment in fragments():
        for model in getattr(fragment, attr):
            anchors = [fragment.after[value] for value in discriminator_values(model, key) if value in fragment.after]
            if not anchors:
                members.append(model)
                continue
            index = next((i for i, m in enumerate(members) if anchors[0] in discriminator_values(m, key)), None)
            if index is None:
                raise FragmentRegistrationError(
                    f"fragment {fragment.country}: {model.__name__} is to follow {key} {anchors[0]!r}, which no model "
                    "before it has"
                )
            members.insert(index + 1, model)
    return members


def event_builder(action: str) -> Callable[[Any], Any] | None:
    """The builder a registered fragment gives its event ``action`` (``SpecFragment.event_builders``), or None."""
    for fragment in _FRAGMENTS.values():
        build = fragment.event_builders.get(action)
        if build is not None:
            return build
    return None


def event_account_fields(action: str) -> tuple[str, ...]:
    """The fields of a fragment's event ``action`` that name accounts (``SpecFragment.event_accounts``)."""
    for fragment in _FRAGMENTS.values():
        if action in fragment.event_accounts:
            return fragment.event_accounts[action]
    return ()


def account_builder(kind: str) -> Callable[[Any], Any] | None:
    """The builder a registered fragment gives its account kind ``kind`` (``SpecFragment.account_builders``), or
    None."""
    for fragment in _FRAGMENTS.values():
        build = fragment.account_builders.get(kind)
        if build is not None:
            return build
    return None


def person_builder_functions(stage: str) -> tuple[Callable[[Any], Any], ...]:
    """Every registered fragment's person builder for build stage ``stage`` (:data:`BUILD_STAGES`), in fragment
    order."""
    return tuple(f.person_builders[stage] for f in fragments() if stage in f.person_builders)


def extractor_functions(stage: str) -> tuple[Callable[[Any], Any], ...]:
    """Every registered fragment's extractor for extraction stage ``stage`` (:data:`EXTRACT_STAGES`), in fragment
    order."""
    return tuple(f.extractors[stage] for f in fragments() if stage in f.extractors)


def check_point_functions(point: str) -> tuple[Callable[..., Any], ...]:
    """Every registered fragment's check at ``point`` (:data:`CHECK_POINTS`), in fragment order."""
    return tuple(f.check_points[point] for f in fragments() if point in f.check_points)


def registration_closed() -> bool:
    """Whether production registration is closed (after the first ``load()``)."""
    return _CLOSED


def close_registration() -> None:
    """Refuse production registrations from now on (``life_model.spec.load`` calls this); tests stay open."""
    global _CLOSED
    _CLOSED = True


def register_fragment(fragment: SpecFragment, *, test_only: bool = False) -> SpecFragment:
    """Register ``fragment`` and reassemble the schema; returns it.

    ``test_only`` marks a stub country's fragment, which tests may register at any time and remove with
    :func:`unregister_fragment`. A production fragment is refused once the first spec has been loaded.

    Raises:
        UnknownCountryError: the fragment's country is not registered.
        FragmentRegistrationError: registration is closed, the country already has a fragment, or an
            account kind, event action, election or legacy field repeats one another fragment registered.
    """
    if fragment.country is not None:
        get_country(fragment.country)
    if _CLOSED and not test_only:
        raise FragmentRegistrationError(
            f"fragment {fragment.country}: registration closed after the first spec was loaded; a country pack "
            "registers its fragment when the schema is imported"
        )
    if fragment.country in _FRAGMENTS:
        owner = "the core" if fragment.country is None else f"country {fragment.country}"
        raise FragmentRegistrationError(f"{owner} already has a spec fragment")
    _check_unique(fragment)
    _FRAGMENTS[fragment.country] = fragment
    if test_only:
        _TEST_ONLY.add(fragment.country)
    try:
        _reassemble()
    except Exception:
        del _FRAGMENTS[fragment.country]
        _TEST_ONLY.discard(fragment.country)
        _reassemble()
        raise
    return fragment


def unregister_fragment(country: str) -> None:
    """Remove a fragment registered with ``test_only=True`` and reassemble the schema."""
    if country not in _TEST_ONLY:
        raise ValueError(f"only a test-only fragment can be unregistered, not {country!r}")
    _TEST_ONLY.discard(country)
    del _FRAGMENTS[country]
    _reassemble()


def load_pack_fragments() -> None:
    """Register the fragment of every known country whose pack supplies one (``Country.spec_fragment``). A test-only
    country's fragment is registered by its test, which can unregister it."""
    for country in known_countries():
        if country.spec_fragment is not None and country.code not in _FRAGMENTS and not is_test_only(country.code):
            fragment = country.spec_fragment()
            if fragment.country != country.code:
                raise ValueError(f"country {country.code}: its spec_fragment is for {fragment.country}")
            register_fragment(fragment)


def on_change(assembler: Callable[[], None]) -> None:
    """Call ``assembler`` after every registration change (the schema rebuilds its unions)."""
    _ASSEMBLERS.append(assembler)


def generation() -> int:
    """A number that changes whenever a fragment is registered or removed: a key for caching an answer read off the
    registered fragments or the spec models."""
    return _GENERATION


def _reassemble() -> None:
    global _GENERATION
    _GENERATION += 1
    for assembler in _ASSEMBLERS:
        assembler()


def _check_unique(fragment: SpecFragment) -> None:
    taken: dict[tuple[str, Any], str] = {}
    for other in _FRAGMENTS.values():
        for key, value in _keys(other):
            taken[(key, value)] = "the core fragment" if other.country is None else other.country
    if fragment.block_field is not None:
        for other in _FRAGMENTS.values():
            if other.block_field == fragment.block_field:
                raise FragmentRegistrationError(
                    f"fragment {fragment.country}: block field {fragment.block_field!r} is {other.country}'s"
                )
    for key, value in _keys(fragment):
        owner = taken.get((key, value))
        if owner is not None:
            raise FragmentRegistrationError(f"fragment {fragment.country}: {key} {value!r} is already {owner}'s")


def _keys(fragment: SpecFragment) -> list[tuple[str, Any]]:
    keys = []
    for models, key in (
        (fragment.accounts, "kind"),
        (fragment.events, "action"),
        (fragment.elections, "election"),
        (fragment.public_pensions, "program"),
        (fragment.documents, "form"),
    ):
        for model in models:
            keys += [(key, value) for value in discriminator_values(model, key)]
    keys += [("kind", code) for code in fragment.account_kinds]
    keys += [("legacy field", path) for path in fragment.legacy_fields]
    return keys
