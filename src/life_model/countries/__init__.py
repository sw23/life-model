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

The U.S. pack (:mod:`life_model.countries.us`) registers itself when this package is imported. Tests
register stub countries with ``register_country(country, test_only=True)`` and remove them with
:func:`unregister_country`.
"""

from collections.abc import Mapping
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
    "get_country",
    "is_test_only",
    "item_block",
    "known_countries",
    "parse_jurisdiction",
    "register_country",
    "require_supported",
    "unregister_country",
]

#: The country a residence belongs to when none is given (and the spec's ``meta.default_country``).
DEFAULT_COUNTRY = "US"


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

    A person can live only in a country listed in ``_SIMULATED`` or in a stub country that a test registered
    with ``test_only=True``.
    """


@dataclass(frozen=True)
class Country:
    """A country pack's registry entry.

    The fields after ``region_aliases`` are the pack's protocol slots; None where the pack has none.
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
#: The real countries a person can live in.
_SIMULATED = frozenset({"US", "CA"})
_TEST_ONLY: set[str] = set()
_TEST_CURRENCIES: dict[str, str] = {}  # test country code -> the currency it registered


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
    """Every registered country, in registration order (the built-in packs first)."""
    return tuple(_COUNTRIES.values())


def is_test_only(code: str) -> bool:
    """Whether ``code`` is a stub country registered with ``test_only=True``."""
    return code in _TEST_ONLY


def register_country(country: Country, *, test_only: bool = False) -> Country:
    """Register ``country`` (and its currency, when the currency table lacks it) and return it.

    A code can be registered once. ``test_only`` marks a stub country that tests register and remove
    (:func:`unregister_country`); such a country can be lived in, where a real non-U.S. country is
    refused.
    """
    if country.code in _COUNTRIES:
        raise ValueError(f"country {country.code} is already registered")
    taken = {p.program for c in _COUNTRIES.values() for p in (c.public_pensions or ())}
    clashes = sorted(p.program for p in (country.public_pensions or ()) if p.program in taken)
    if clashes:
        raise ValueError(f"country {country.code}: public pension programs {clashes} are already registered")
    new_currency = country.currency.code not in {c.code for c in known_currencies()}
    register_currency(country.currency, test_only=test_only)
    _COUNTRIES[country.code] = country
    if test_only:
        _TEST_ONLY.add(country.code)
        if new_currency:
            _TEST_CURRENCIES[country.code] = country.currency.code
    return country


def unregister_country(code: str) -> None:
    """Remove a country registered with ``test_only=True``, and the currency it registered."""
    if code not in _TEST_ONLY:
        raise ValueError(f"only a test-only country can be unregistered, not {code!r}")
    _TEST_ONLY.discard(code)
    del _COUNTRIES[code]
    currency = _TEST_CURRENCIES.pop(code, None)
    if currency is not None and not any(c.currency.code == currency for c in _COUNTRIES.values()):
        unregister_currency(currency)


def require_supported(code: str) -> Country:
    """The registered :class:`Country` for ``code``, if a person may live there in this release.

    Raises:
        UnknownCountryError: ``code`` is not registered.
        UnsupportedCountryError: a real country the engine does not simulate;
            a test-only country is allowed.
    """
    pack = get_country(code)
    if pack.code not in _SIMULATED and not is_test_only(pack.code):
        raise UnsupportedCountryError(
            f"{pack.name} ({pack.code}) is registered but cannot be simulated: a person can live only in "
            f"{', '.join(sorted(_SIMULATED))}"
        )
    return pack


def parse_jurisdiction(country: str | None = None, **region_field: str | None) -> Jurisdiction:
    """Parse a country and its region field into a :class:`~life_model.jurisdiction.Jurisdiction`.

    ``country`` defaults to :data:`DEFAULT_COUNTRY`, so ``parse_jurisdiction(state="CA")`` is
    California. At most one region keyword may be given, and it must be the country's own
    ``region_field``: ``parse_jurisdiction("ZZ", state="N")`` raises :class:`RegionFieldError` naming
    the field ``ZZ`` uses. A region value of None gives a country-level jurisdiction.

    Raises:
        UnknownCountryError: ``country`` is not registered.
        RegionFieldError: a region keyword that is not the country's region field, or more than one.
        UnknownRegionError: the region code is not in the country's table.
    """
    pack = get_country(DEFAULT_COUNTRY if country is None else country)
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


# The built-in packs register on import, in a fixed order (registration order is the order every
# registry-derived listing uses).
from . import us as _us  # noqa: F401, I001  (the United States first)
from . import ca as _ca  # noqa: F401
