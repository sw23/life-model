# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Spec fragments: the parts of the household spec the core and each country pack contribute.

The core fragment (:mod:`life_model.spec.core_fragment`, ``country`` None) registers the account kinds and events
every country shares. A pack describes its own part of the spec as a :class:`SpecFragment`:

* ``residence``: its residence entry model, discriminated on ``country`` (``{from: 2031-04, country: US,
  state: NY}``), the object form of ``people[].residency``; it subclasses ``schema.ResidenceEntry`` (the
  ``from`` month) and adds ``country`` and the country's region field. The schema also adds the region
  field (``Country.region_field``) to ``people[]`` and the ``move`` event when it is not already there;
* ``person_block``: its person-level block model, the field ``people[].<block_field>``. The builder delivers a
  person's block to their profile for the country (``CountryProfile.spec_block``), where the pack reads it;
* ``item_blocks``: its blocks on neutral items, ``{schema model name: block model}`` (``{"Home": ..., "Job":
  ...}``), each the field ``<block_field>`` of that model (``housing[].canada``, ``jobs[].canada``, and so a
  ``buy_home`` event's ``home.canada``), written only when set. The builder delivers an item's block to the agent
  built from it (``agent.country_blocks[<country>]``, read with :func:`life_model.countries.item_block`) and the
  extractor writes it back;
* ``accounts``: its account kinds (models discriminated on ``kind``);
* ``account_kinds``: the codes of its registered account kinds (``Country.account_kinds``) written with the
  generic ``{kind: <code>, country: <cc>}`` entry (``schema.RegisteredAccount``);
* ``events``: its events (models discriminated on ``action``, subclasses of ``EventBase``);
* ``event_builders``: the builder of each of its events, by action: called with a
  :class:`~life_model.spec.events.FragmentEventContext` when the household is built, it returns the engine's
  ``LifeEvent`` objects that carry the event out (none when it applies the event at once), so the neutral builder
  never names a country's events;
* ``elections``: its elections (models discriminated on ``election``);
* ``after``: where some of its accounts and events go in the assembled unions: by kind or action, the kind or
  action each directly follows (another fragment's, or one of its own placed before it); the others follow
  everything assembled before them;
* ``legacy_fields``: the spec paths of its fields that live outside its block, at the top level (the U.S.
  fields keep that placement, so every existing spec validates unchanged). The docs list them in the country's
  section and show the money units of the fields and of the models under them in the country's currency;
* ``block_aliases``: person fields in the legacy placement that its person block also takes under the same name
  (``people[].us.social_security`` for ``people[].social_security``). The block's spelling is the canonical one
  in the docs; either spelling gives the same person, and giving both is the schema error
  ``duplicate_country_field``. The person holds the value at the top level, so the builder, the validator and
  the extractor read one place, and a dump writes each field the way the spec spelled it;
* ``checks``: the country's own validator checks, each ``(spec, config) -> findings``, run by
  :func:`life_model.spec.validate.validate_spec` after the neutral checks.

:mod:`life_model.spec.schema` builds the ``Account``, ``Event``, ``Residence`` and ``Election``
unions and the person blocks from :func:`fragments`: the core fragment first, then the countries' in
registration order of the known countries, each model placed by ``after`` when it names one, so the schema is
deterministic. A built-in pack supplies its fragment through ``Country.spec_fragment`` (a zero-argument
callable), which the schema loads at import. A test registers a stub country's fragment with
``register_fragment(fragment, test_only=True)``, which reassembles the schema, and removes it with
:func:`unregister_fragment`. Production registration closes at the first :func:`life_model.spec.load`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel

from ..countries import get_country, known_countries

__all__ = [
    "FragmentRegistrationError",
    "SpecFragment",
    "block_description",
    "close_registration",
    "discriminator_values",
    "event_builder",
    "fragment_for",
    "fragments",
    "load_pack_fragments",
    "on_change",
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


@dataclass(frozen=True)
class SpecFragment:
    """One country's part of the household spec, or the core part every country shares (``country`` None)."""

    #: ISO 3166-1 alpha-2 code of a registered country; None for the core fragment.
    country: str | None
    #: The residence entry model; its ``country`` field is ``Literal[<country>]``.
    residence: type[BaseModel] | None = None
    #: The person-level block model, placed at ``people[].<block_field>``; a person's block is delivered to their
    #: profile for the country (``CountryProfile.spec_block``) when the household is built.
    person_block: type[BaseModel] | None = None
    #: The person field name of the block (``"canada"``); given when ``person_block`` or ``item_blocks`` is.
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
    #: Election models, each with an ``election`` literal.
    elections: tuple[type[BaseModel], ...] = ()
    #: Where some of ``accounts`` and ``events`` go in the assembled unions: each key is the kind or action of one of
    #: them, and its value the kind or action it directly follows (another fragment's model, or one of this
    #: fragment's placed before it). A model not named here follows everything assembled before it.
    after: Mapping[str, str] = field(default_factory=dict, hash=False)
    #: Spec paths of the country's fields placed outside its block (``"people[].state"``).
    legacy_fields: tuple[str, ...] = ()
    #: Person fields in the legacy placement that ``person_block`` also declares, under the same name and type: either
    #: spelling sets the person's field (see the module docstring).
    block_aliases: tuple[str, ...] = ()
    #: The country's own validator checks: each is called with the spec and its ``FinancialConfig`` and returns
    #: ``life_model.spec.validate.Finding`` objects (it should return none for a spec that does not involve the
    #: country, and be cheap then).
    checks: tuple[Callable[[Any, Any], Any], ...] = ()

    def __post_init__(self) -> None:
        if self.country is None and (self.residence, self.person_block, self.block_field) != (None, None, None):
            raise ValueError("the core fragment has no residence entry or person block")
        if self.person_block is not None and self.block_field is None:
            raise ValueError(f"fragment {self.country}: person_block and block_field must be given together")
        if self.item_blocks and self.block_field is None:
            raise ValueError(f"fragment {self.country}: item_blocks need block_field (the blocks' field name)")
        if self.block_field is not None and self.person_block is None and not self.item_blocks:
            raise ValueError(f"fragment {self.country}: person_block and block_field must be given together")
        object.__setattr__(self, "item_blocks", MappingProxyType(dict(self.item_blocks)))
        for name in ("accounts", "account_kinds", "events", "elections", "legacy_fields", "block_aliases", "checks"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, "event_builders", MappingProxyType(dict(self.event_builders)))
        object.__setattr__(self, "after", MappingProxyType(dict(self.after)))
        for name in self.block_aliases:
            if self.person_block is None or name not in self.person_block.model_fields:
                raise ValueError(f"fragment {self.country}: block alias {name!r} is not a field of its person block")
            if f"people[].{name}" not in self.legacy_fields:
                raise ValueError(f"fragment {self.country}: block alias {name!r} is not one of its legacy fields")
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
        if self.residence is not None and discriminator_values(self.residence, "country") != (self.country,):
            raise ValueError(
                f"fragment {self.country}: the residence model's 'country' must be Literal[{self.country!r}]"
            )
        for models, key in ((self.accounts, "kind"), (self.events, "action"), (self.elections, "election")):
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


def block_description(fragment: SpecFragment) -> str:
    """The description of the fragment's ``people[].<block_field>`` field."""
    country = get_country(fragment.country)
    return f"{country.name} ({country.code}) fields of this person."


def item_block_description(fragment: SpecFragment, model_name: str) -> str:
    """The description of the fragment's block on items of the schema model ``model_name``."""
    country = get_country(fragment.country)
    return f"{country.name} ({country.code}) fields of this {model_name.lower()}."


def region_field(country: str) -> str | None:
    """The name of ``country``'s region field in the spec (``"state"``), or None for a country without regions."""
    return get_country(country).region_field


def region_fields() -> tuple[str, ...]:
    """Every registered country fragment's region field name, in fragment order, without repeats."""
    names = (region_field(fragment.country) for fragment in fragments() if fragment.country is not None)
    return tuple(dict.fromkeys(name for name in names if name is not None))


def region_values(item: BaseModel) -> dict[str, str]:
    """The region fields set on a spec person, residence entry or move event (``{"state": "CA"}``)."""
    return {name: value for name in region_fields() if (value := getattr(item, name, None)) is not None}


_FRAGMENTS: dict[str | None, SpecFragment] = {}
_TEST_ONLY: set[str] = set()
_CLOSED = False
_ASSEMBLERS: list[Callable[[], None]] = []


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
            account kind, event action or election repeats one another fragment registered.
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
    """Register the fragment of every known country whose pack supplies one (``Country.spec_fragment``)."""
    for country in known_countries():
        if country.spec_fragment is not None and country.code not in _FRAGMENTS:
            fragment = country.spec_fragment()
            if fragment.country != country.code:
                raise ValueError(f"country {country.code}: its spec_fragment is for {fragment.country}")
            register_fragment(fragment)


def on_change(assembler: Callable[[], None]) -> None:
    """Call ``assembler`` after every registration change (the schema rebuilds its unions)."""
    _ASSEMBLERS.append(assembler)


def _reassemble() -> None:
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
                    f"fragment {fragment.country}: person block {fragment.block_field!r} is {other.country}'s"
                )
    for key, value in _keys(fragment):
        owner = taken.get((key, value))
        if owner is not None:
            raise FragmentRegistrationError(f"fragment {fragment.country}: {key} {value!r} is already {owner}'s")


def _keys(fragment: SpecFragment) -> list[tuple[str, Any]]:
    keys = []
    for models, key in ((fragment.accounts, "kind"), (fragment.events, "action"), (fragment.elections, "election")):
        for model in models:
            keys += [(key, value) for value in discriminator_values(model, key)]
    keys += [("kind", code) for code in fragment.account_kinds]
    return keys
