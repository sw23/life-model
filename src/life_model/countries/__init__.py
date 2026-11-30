# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The country registry: each supported country is a pack that registers a :class:`Country`.

A :class:`Country` carries its ISO 3166-1 alpha-2 code, its name, its :class:`~life_model.currency.Currency`
and its region table. Each country names its own region field (``state`` for the U.S.); there is no
generic ``region`` field in the household spec, so ``state: CA`` always means California.
:func:`parse_jurisdiction` turns a country plus that country's region field into a
:class:`~life_model.jurisdiction.Jurisdiction`, and rejects a region field that belongs to another
country with a message naming the right one.

An unknown country or region code is an error (:class:`UnknownCountryError`,
:class:`UnknownRegionError`), never a fallback. Codes are case-sensitive.

A pack is a subpackage named by its code in lowercase (``countries/us/``) whose module defines its
:class:`Country` as ``COUNTRY``. Importing this package discovers every pack (:func:`discover_countries`) and
registers them in ``(order, code)`` order, which is the order of every registry-derived listing; a subpackage without
``COUNTRY`` is skipped. Tests register stub countries with ``register_country(country, test_only=True)`` and remove
them with :func:`unregister_country`.

The default country (:func:`default_country`) is registry state: the simulated pack with the lowest ``(order, code)``
unless :func:`set_default_country` or :func:`default_country_as` names another. It is the country of a residence given
without one and the source of the reporting currency; a model fixes its own at construction
(``LifeModel.default_country``).
"""

import importlib
import pkgutil
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ..currency import Currency, known_currencies, register_currency, unregister_currency
from ..jurisdiction import Jurisdiction
from ..public_pension import PublicPension
from ..tax_system import TaxSystem

__all__ = [
    "DEFAULT_COUNTRY",
    "Country",
    "CountryRuleMissing",
    "RegionFieldError",
    "UnknownCountryError",
    "UnknownRegionError",
    "UnsupportedCountryError",
    "default_country",
    "default_country_as",
    "discover_countries",
    "get_country",
    "is_test_only",
    "item_block",
    "known_countries",
    "on_register",
    "parse_jurisdiction",
    "region_field_country",
    "register_country",
    "registry_generation",
    "require_supported",
    "set_default_country",
    "unregister_country",
]


def item_block(agent: Any, country: str) -> Any:
    """Country ``country``'s block on the item ``agent`` was built from (a job's ``jobs[].canada``: the fragment's
    ``item_blocks``), or None."""
    blocks = getattr(agent, "country_blocks", None)
    return None if not blocks else blocks.get(country)


class UnknownCountryError(ValueError):
    """A country code with no registered pack (an error, never a silent fallback)."""


class UnknownRegionError(ValueError):
    """A region code that is not in its country's region table."""


class RegionFieldError(ValueError):
    """A region given under a field the country does not use (``{country: CA, state: ON}``)."""


class CountryRuleMissing(RuntimeError):
    """A country pack's rule that is not filled in yet (a pack raises a subclass naming what is missing).

    Deliberately not a ``NotImplementedError``, which some neutral code reads as "this system has no view": a
    missing rule must stop a run. Code that only *inspects* a pack (the validator asking a program's claim ages)
    catches it and leaves the finding to the pack's own checks."""


class UnsupportedCountryError(ValueError):
    """A residence in a registered country the engine cannot simulate.

    A person can live only in a country whose pack sets ``Country.simulated``, or in a stub country that a test
    registered with ``test_only=True``.
    """


@dataclass(frozen=True)
class Country:
    """A country pack's registry entry.

    The fields after ``region_aliases`` are the pack's protocol slots; None (or False) where the pack has none.
    """

    #: ISO 3166-1 alpha-2 code (``"US"``).
    code: str
    #: Display name (``"United States"``).
    name: str
    #: The country's currency.
    currency: Currency
    #: The name of the country's region field in the spec (``"state"``), or None for a country
    #: without regions.
    region_field: str | None = None
    #: The region codes the pack accepts (for the U.S., the state codes plus ``DEFAULT``).
    regions: frozenset[str] = frozenset()
    #: Extra spellings accepted for a region, mapped to its code.
    region_aliases: Mapping[str, str] = field(default_factory=dict)
    #: The country's config model, a ``CountryConfigModel`` subclass (``USConfigModel`` for the U.S.).
    config_model: Any | None = None
    #: The country's :class:`~life_model.tax_system.TaxSystem`, whose ``country`` is this code.
    tax_system: TaxSystem | None = None
    #: The country's account kinds (``life_model.account.rules.AccountKind``): a tuple, or a zero-argument
    #: callable returning one (so the pack can import its rules lazily). Read through ``account.rules.account_kinds``.
    account_kinds: Any | None = None
    #: The country's public pension programs, :class:`~life_model.public_pension.PublicPension` objects whose
    #: ``country`` is this code and whose ``program`` names are unique across countries.
    public_pensions: tuple[PublicPension, ...] | None = None
    #: The country's :class:`~life_model.health_system.HealthSystem`, for its residents; None: no public
    #: health model (``NoHealthSystem``, the validator's ``no_public_health_model``).
    health_system: Any | None = None
    #: The country's :class:`~life_model.property_rules.PropertyRules`, for homes in it; None: none.
    property_rules: Any | None = None
    #: The country's :class:`~life_model.mortality_table.MortalityTable`, read for the months a person
    #: lives there; None: no mortality model.
    mortality_table: Any | None = None
    #: The country's realized-economy series.
    realized_economy: Any | None = None
    #: The pack's realized exchange-rate history: a mapping, or a zero-argument callable returning one, of
    #: ``"BASE/QUOTE"`` tables in the format of ``config/data/realized_fx.yaml`` (units of the quote per unit of the
    #: base, ``monthly`` and ``annual_average``), read by an FX pair in ``realized`` mode (``life_model.fx``) beside
    #: that file's. A pair (or its inverse) may be given by one source only. None: none.
    realized_fx: Any | None = None
    #: A zero-argument callable returning the pack's ``life_model.spec.fragments.SpecFragment``;
    #: the spec schema calls it at import, so it imports the schema lazily.
    spec_fragment: Any | None = None
    #: ``(person, code) -> CountryProfile``: builds a person's part for this country (the U.S.
    #: ``USProfile``). None gives the plain, empty ``life_model.people.country_profile.CountryProfile``.
    profile_factory: Any | None = None
    #: The country's own model-frame columns (:mod:`life_model.frame_columns`): a tuple, or a
    #: zero-argument callable returning one, of core column titles the country owns (the U.S. keeps every current
    #: column) and ``FrameColumn`` objects appended for a model that involves the country. None: none.
    frame_columns: Any | None = None
    #: Where the pack sorts among the discovered packs, which register in ``(order, code)`` order (the U.S. is 0,
    #: Canada 10).
    order: int = 100
    #: Whether a person may live in the country (:func:`require_supported`); a pack whose law is not modeled
    #: leaves it False.
    simulated: bool = False
    #: ``(model, region) -> None``: the pack's check of a region a person lives in, raising when the model cannot
    #: simulate it (a U.S. state needs a state tax pack); None: every region in the table is accepted.
    check_region: Any | None = None
    #: The pack's own invariants, ``(name, check, after)`` triples: ``check(ctx) -> list[Violation]`` like the
    #: neutral ones in :mod:`life_model.invariants`, run after the invariant named ``after`` (None: last).
    invariants: tuple[tuple[str, Any, str | None], ...] | None = None
    #: The tools (:mod:`life_model.tools` names) that support a household in the country beyond those that support
    #: every country; None: none.
    supported_tools: frozenset[str] | None = None
    #: ``(spec, year, *, actuals, seed, checks) -> report``: the pack's reconciliation of a simulated year with the
    #: forms a household filed there (``life_model.reconcile`` calls the reconciler of the country whose spec fragment
    #: keeps the ``actuals`` records); None: none.
    reconciler: Any | None = None
    #: Whether the country's own frame columns stand in for the neutral ones in a model that involves only this
    #: country (a legacy frame).
    frame_replaces_neutral: bool = False
    #: Whether the country's returns also answer to the two-part ``(year, unit_id)`` key of ``tax_returns``.
    legacy_return_keys: bool = False
    #: ``(person) -> float | None``: the age at which the country marks a resident with the retirement-age event
    #: (``EventKind.RETIREMENT_AGE``); None (or no slot): the country marks none.
    retirement_event_age: Any | None = None
    #: The attribute names the pack installs on neutral classes for its legacy spellings
    #: (:class:`~life_model.people.country_profile.AliasTable`); None: none.
    aliases: Any | None = None

    def __post_init__(self) -> None:
        Jurisdiction(self.code)  # validates the code's shape
        if not isinstance(self.currency, Currency):
            raise TypeError(f"Country {self.code}: currency must be a Currency, got {self.currency!r}")
        if self.tax_system is not None:
            if not isinstance(self.tax_system, TaxSystem):
                raise TypeError(f"Country {self.code}: tax_system must be a TaxSystem, got {self.tax_system!r}")
            if self.tax_system.country != self.code:
                raise ValueError(f"Country {self.code}: its tax system is {self.tax_system.country!r}'s")
            if self.tax_system.currency != self.currency.code:
                raise ValueError(
                    f"Country {self.code}: its tax system's currency {self.tax_system.currency!r} "
                    f"is not {self.currency.code!r}"
                )
        if self.public_pensions is not None:
            pensions = tuple(self.public_pensions)
            for pension in pensions:
                if not isinstance(pension, PublicPension):
                    raise TypeError(f"Country {self.code}: public_pensions must be PublicPensions, got {pension!r}")
                if pension.country != self.code:
                    raise ValueError(
                        f"Country {self.code}: its public pension {pension.program!r} is {pension.country!r}'s"
                    )
            object.__setattr__(self, "public_pensions", pensions)
        self._check_hooks()
        self._check_registry_slots()
        object.__setattr__(self, "regions", frozenset(self.regions))
        object.__setattr__(self, "region_aliases", MappingProxyType(dict(self.region_aliases)))
        if bool(self.region_field) != bool(self.regions):
            raise ValueError(f"Country {self.code}: region_field and regions must be given together")
        if self.region_field == "country":
            raise ValueError(f"Country {self.code}: 'country' cannot be a region field")
        unknown = {alias: code for alias, code in self.region_aliases.items() if code not in self.regions}
        if unknown:
            raise ValueError(f"Country {self.code}: region aliases point at unknown regions {unknown}")

    def _check_hooks(self) -> None:
        """The health system and property rules implement their protocols and are this country's."""
        from ..health_system import HealthSystem
        from ..mortality_table import MortalityTable
        from ..property_rules import PropertyRules

        for name, protocol in (("health_system", HealthSystem), ("property_rules", PropertyRules)):
            hook = getattr(self, name)
            if hook is None:
                continue
            if not isinstance(hook, protocol):
                raise TypeError(f"Country {self.code}: {name} must be a {protocol.__name__}, got {hook!r}")
            if hook.country != self.code:
                raise ValueError(f"Country {self.code}: its {name} is {hook.country!r}'s")
        if self.mortality_table is not None and not isinstance(self.mortality_table, MortalityTable):
            raise TypeError(
                f"Country {self.code}: mortality_table must be a MortalityTable, got {self.mortality_table!r}"
            )

    def _check_registry_slots(self) -> None:
        """The order, the flags, the callables, the invariants and the tool names have their types."""
        if not isinstance(self.order, int) or isinstance(self.order, bool):
            raise TypeError(f"Country {self.code}: order must be an int, got {self.order!r}")
        for name in ("simulated", "frame_replaces_neutral", "legacy_return_keys"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"Country {self.code}: {name} must be a bool, got {getattr(self, name)!r}")
        for name in ("check_region", "reconciler", "retirement_event_age"):
            if getattr(self, name) is not None and not callable(getattr(self, name)):
                raise TypeError(f"Country {self.code}: {name} must be callable, got {getattr(self, name)!r}")
        if self.invariants is not None:
            invariants = tuple(tuple(entry) for entry in self.invariants)
            for entry in invariants:
                if not (
                    len(entry) == 3
                    and isinstance(entry[0], str)
                    and callable(entry[1])
                    and (entry[2] is None or isinstance(entry[2], str))
                ):
                    raise TypeError(f"Country {self.code}: an invariant is (name, check, after), got {entry!r}")
            object.__setattr__(self, "invariants", invariants)
        if self.supported_tools is not None:
            tools = self.supported_tools
            if isinstance(tools, str) or not all(isinstance(tool, str) for tool in tools):
                raise TypeError(f"Country {self.code}: supported_tools must be tool names, got {tools!r}")
            object.__setattr__(self, "supported_tools", frozenset(tools))
        if self.aliases is not None:
            from ..people.country_profile import AliasTable

            if not isinstance(self.aliases, AliasTable):
                raise TypeError(f"Country {self.code}: aliases must be an AliasTable, got {self.aliases!r}")

    @property
    def has_regions(self) -> bool:
        """Whether the country has a region table (and so a region field)."""
        return bool(self.regions)

    def parse_region(self, code: str | None) -> str | None:
        """The pack's code for region ``code`` (an alias resolves to its code); None stays None.

        Raises :class:`UnknownRegionError` for a code that is not in the table, including a lowercase
        spelling of a known code (codes are case-sensitive; the message names the uppercase one).
        """
        if code is None:
            return None
        if not isinstance(code, str):
            raise UnknownRegionError(f"{self.name} region codes are strings, got {code!r}")
        if not self.has_regions:
            raise UnknownRegionError(f"{self.name} ({self.code}) has no regions, got {code!r}")
        if code in self.regions:
            return code
        if code in self.region_aliases:
            return self.region_aliases[code]
        hint = ""
        upper = code.upper()
        if upper != code and (upper in self.regions or upper in self.region_aliases):
            hint = f"; did you mean {upper!r}? Codes are uppercase"
        raise UnknownRegionError(
            f"unknown {self.name} {self.region_field} {code!r}{hint} (known: {', '.join(sorted(self.regions))})"
        )

    def jurisdiction(self, region: str | None = None) -> Jurisdiction:
        """The :class:`~life_model.jurisdiction.Jurisdiction` for ``region`` (parsed by :meth:`parse_region`)."""
        return Jurisdiction(self.code, self.parse_region(region))


_COUNTRIES: dict[str, Country] = {}
_TEST_ONLY: set[str] = set()
_TEST_CURRENCIES: dict[str, str] = {}  # test country code -> the currency it registered
_ON_REGISTER: list[Callable[[Country], None]] = []


def get_country(code: str) -> Country:
    """The registered :class:`Country` for ``code``; raises :class:`UnknownCountryError` otherwise.

    Codes are case-sensitive: ``"us"`` is an error whose message names ``"US"``.
    """
    found = _COUNTRIES.get(code)
    if found is not None:
        return found
    hint = ""
    if isinstance(code, str) and code.upper() in _COUNTRIES:
        hint = f"; did you mean {code.upper()!r}? Codes are uppercase"
    raise UnknownCountryError(f"unknown country {code!r}{hint} (known: {', '.join(_COUNTRIES)})")


def known_countries() -> tuple[Country, ...]:
    """Every registered country, in registration order: the discovered packs by ``(order, code)``, then any
    registered later (a test's stub countries)."""
    return tuple(_COUNTRIES.values())


def is_test_only(code: str) -> bool:
    """Whether ``code`` is a stub country registered with ``test_only=True``."""
    return code in _TEST_ONLY


def register_country(country: Country, *, test_only: bool = False) -> Country:
    """Register ``country`` (and its currency, when the currency table lacks it) and return it.

    A code can be registered once. ``test_only`` marks a stub country that tests register and remove
    (:func:`unregister_country`); such a country can be lived in whether or not it sets ``simulated``.
    """
    if country.code in _COUNTRIES:
        raise ValueError(f"country {country.code} is already registered")
    taken = {p.program for c in _COUNTRIES.values() for p in (c.public_pensions or ())}
    clashes = sorted(p.program for p in (country.public_pensions or ()) if p.program in taken)
    if clashes:
        raise ValueError(f"country {country.code}: public pension programs {clashes} are already registered")
    for callback in _ON_REGISTER:
        callback(country)
    new_currency = country.currency.code not in {c.code for c in known_currencies()}
    register_currency(country.currency, test_only=test_only)
    _COUNTRIES[country.code] = country
    _changed()
    if test_only:
        _TEST_ONLY.add(country.code)
        if new_currency:
            _TEST_CURRENCIES[country.code] = country.currency.code
    return country


_GENERATION = 0


def _changed() -> None:
    global _GENERATION
    _GENERATION += 1


def registry_generation() -> int:
    """A number that changes whenever a country is registered or removed: a key for caching an answer read off the
    registry."""
    return _GENERATION


def on_register(callback: Callable[[Country], None]) -> None:
    """Call ``callback(country)`` for every registered country now and for each one registered later, before it joins
    the registry (a callback that raises refuses the registration): how a neutral class gains what a pack declares,
    such as ``Person``'s region properties."""
    for country in _COUNTRIES.values():
        callback(country)
    _ON_REGISTER.append(callback)


def region_field_country(name: str) -> str | None:
    """The code of the one registered country whose region field is ``name`` (``"state"``: the U.S.), or None when no
    country or more than one uses it."""
    owners = [country.code for country in _COUNTRIES.values() if country.region_field == name]
    return owners[0] if len(owners) == 1 else None


def unregister_country(code: str) -> None:
    """Remove a country registered with ``test_only=True``, and the currency it registered."""
    if code not in _TEST_ONLY:
        raise ValueError(f"only a test-only country can be unregistered, not {code!r}")
    global _DEFAULT
    _TEST_ONLY.discard(code)
    del _COUNTRIES[code]
    _changed()
    if _DEFAULT == code:
        _DEFAULT = None
    currency = _TEST_CURRENCIES.pop(code, None)
    if currency is not None and not any(c.currency.code == currency for c in _COUNTRIES.values()):
        unregister_currency(currency)


def require_supported(code: str) -> Country:
    """The registered :class:`Country` for ``code``, if a person may live there in this release.

    Raises:
        UnknownCountryError: ``code`` is not registered.
        UnsupportedCountryError: a country whose pack does not set ``simulated``;
            a test-only country is allowed.
    """
    pack = get_country(code)
    if not pack.simulated and not is_test_only(pack.code):
        raise UnsupportedCountryError(
            f"{pack.name} ({pack.code}) is registered but cannot be simulated: a person can live only in "
            f"{', '.join(sorted(_simulated_codes()))}"
        )
    return pack


def _simulated_codes() -> frozenset[str]:
    """The registered countries whose packs set ``simulated``."""
    return frozenset(c.code for c in _COUNTRIES.values() if c.simulated)


#: The country :func:`set_default_country` named, or None for the simulated pack with the lowest ``(order, code)``.
_DEFAULT: str | None = None


def default_country() -> str:
    """The default country's code: the one :func:`set_default_country` named, else the simulated pack with the lowest
    ``(order, code)``.

    Raises:
        UnknownCountryError: no country is set and no registered pack is simulated.
    """
    if _DEFAULT is not None:
        return _DEFAULT
    simulated = [c for c in _COUNTRIES.values() if c.simulated]
    if not simulated:
        raise UnknownCountryError("no registered country can be simulated, so there is no default country")
    return min(simulated, key=lambda country: (country.order, country.code)).code


def set_default_country(code: str | None) -> None:
    """Make ``code`` the default country (:func:`default_country`); None restores the simulated pack with the lowest
    ``(order, code)``.

    Raises:
        UnknownCountryError: ``code`` is not registered.
        UnsupportedCountryError: ``code`` cannot be lived in (:func:`require_supported`).
    """
    global _DEFAULT
    _DEFAULT = None if code is None else require_supported(code).code


@contextmanager
def default_country_as(code: str) -> Iterator[str]:
    """Make ``code`` the default country inside the ``with`` block (:func:`set_default_country`), then restore the
    previous setting; yields the code."""
    global _DEFAULT
    previous = _DEFAULT
    set_default_country(code)
    try:
        yield code
    finally:
        _DEFAULT = previous


def __getattr__(name: str) -> Any:
    """``DEFAULT_COUNTRY``: :func:`default_country`. ``_SIMULATED``: the codes of the registered countries a person may
    live in (:attr:`Country.simulated`)."""
    if name == "DEFAULT_COUNTRY":
        return default_country()
    if name == "_SIMULATED":
        return _simulated_codes()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def parse_jurisdiction(country: str | None = None, **region_field: str | None) -> Jurisdiction:
    """Parse a country and its region field into a :class:`~life_model.jurisdiction.Jurisdiction`.

    ``country`` defaults to :func:`default_country`, so ``parse_jurisdiction(state="CA")`` is California while the
    U.S. is the default. At most one region keyword may be given, and it must be the country's own ``region_field``:
    ``parse_jurisdiction("ZZ", state="N")`` raises :class:`RegionFieldError` naming the field ``ZZ`` uses. A region
    value of None gives a country-level jurisdiction.

    Raises:
        UnknownCountryError: ``country`` is not registered.
        RegionFieldError: a region keyword that is not the country's region field, or more than one.
        UnknownRegionError: the region code is not in the country's table.
    """
    pack = get_country(default_country() if country is None else country)
    if len(region_field) > 1:
        raise RegionFieldError(
            f"give one region field, not {', '.join(sorted(region_field))}: {pack.name} uses {_field_name(pack)}"
        )
    if not region_field:
        return Jurisdiction(pack.code)
    (name, value), *_ = region_field.items()
    if name != pack.region_field:
        owners = [c.name for c in _COUNTRIES.values() if c.region_field == name]
        belongs = f" ({name!r} is the {' and '.join(owners)} field)" if owners else ""
        raise RegionFieldError(f"{pack.name} ({pack.code}) uses {_field_name(pack)}, not {name!r}{belongs}")
    return pack.jurisdiction(value)


def _field_name(pack: Country) -> str:
    return f"{pack.region_field!r}" if pack.region_field else "no region field"


#: A pack's subpackage name: its country code in lowercase.
_PACK_NAME = re.compile(r"[a-z]{2}")


def discover_countries(package: str = __name__) -> tuple[Country, ...]:
    """The country packs under ``package``, sorted by ``(order, code)``.

    Each subpackage named by a two-letter lowercase code is imported; one whose module defines ``COUNTRY`` (a
    :class:`Country` whose code is the subpackage's name in uppercase) is a pack, and one without it is skipped.
    Discovering registers nothing.
    """
    found = []
    for info in pkgutil.iter_modules(importlib.import_module(package).__path__):
        if not info.ispkg or not _PACK_NAME.fullmatch(info.name):
            continue
        country = getattr(importlib.import_module(f"{package}.{info.name}"), "COUNTRY", None)
        if country is None:
            continue
        if not isinstance(country, Country):
            raise TypeError(f"{package}.{info.name}.COUNTRY must be a Country, got {country!r}")
        if country.code != info.name.upper():
            raise ValueError(f"{package}.{info.name}.COUNTRY is {country.code}'s, not {info.name.upper()}'s")
        found.append(country)
    return tuple(sorted(found, key=lambda country: (country.order, country.code)))


def _register_discovered() -> None:
    """Register every discovered pack, in ``(order, code)`` order."""
    for country in discover_countries():
        register_country(country)


_register_discovered()
