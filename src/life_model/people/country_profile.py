# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``CountryProfile``: the per-person state one country keeps, and the alias tables packs install.

Some state belongs to one country but follows a person across years: carryforwards, registered-plan
room, a public-pension record, elections. It lives in ``person.profile(cc)``, not in attributes on
``Person``. A person gets a profile for every country they connect to (a residence, a citizenship,
or an account or job that names the country), and keeps it after they leave, so the state is still there
when they come back. Code of a country's pack may also ask for a person's record before the country connects
(``Person.country_record``); the record is kept aside and becomes the profile on connection.

A country pack supplies its profile class as ``Country.profile_factory`` (``(person, code) -> profile``);
without one a profile is this empty container. The U.S. pack's is
:class:`~life_model.countries.us.profile.USProfile`, which holds the U.S. tax state that
``Person`` also exposes under its legacy attribute names (an alias table, below).

**Elections** (:class:`ElectionTerm`) are choices on the country's tax return, each in effect for some tax years: a
foreign income exclusion, a treaty election that makes a foreign account deferred. :meth:`CountryProfile.elect` makes
one and :meth:`CountryProfile.election` answers what was chosen for a year.

A person's ``public_pensions`` entries in the household spec are delivered to their profile for each program's country
as :attr:`CountryProfile.pension_inputs` when the household is built, where the pack reads them.

**Alias tables.** A pack may give neutral classes attribute names of its own (``Country.aliases``, an
:class:`AliasTable`): legacy spellings such as ``person.filing_status`` or ``unit.agi()``, which read the pack's
profile, its filing unit or a pack function. A neutral class that takes them calls :func:`accepts_aliases` once it is
defined; the registry installs each pack's aliases on it then and whenever a pack registers. A name that is already
an attribute of the class, or another country's alias, refuses the pack's registration. The aliases grant nothing a
pack could not do through the neutral API; new packs are asked not to add legacy spellings.
"""

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .person import Person

__all__ = ["Alias", "AliasTable", "CountryProfile", "ElectionTerm", "accepts_aliases", "installed_alias"]


@dataclass(frozen=True)
class ElectionTerm:
    """An election in effect from ``first_year`` to ``last_year`` (tax years, inclusive; None: open-ended)."""

    #: The election's name in its country's tax system.
    name: str
    #: What was chosen; True for an election that is only made.
    value: Any = True
    first_year: int | None = None
    last_year: int | None = None

    def __post_init__(self) -> None:
        if self.first_year is not None and self.last_year is not None and self.last_year < self.first_year:
            raise ValueError(f"election {self.name!r} ends in {self.last_year}, before it starts in {self.first_year}")

    def covers(self, year: int) -> bool:
        """Whether the election is in effect for tax year ``year``."""
        return (self.first_year is None or self.first_year <= year) and (
            self.last_year is None or year <= self.last_year
        )

    def overlaps(self, other: "ElectionTerm") -> bool:
        """Whether both are the same election with a tax year in common."""
        return (
            self.name == other.name
            and (self.last_year is None or other.first_year is None or other.first_year <= self.last_year)
            and (other.last_year is None or self.first_year is None or self.first_year <= other.last_year)
        )


class CountryProfile:
    """One country's part of a person (a pack subclasses it for its own state)."""

    #: The balance due (a liability) and the refund receivable (an asset) on the return whose balances carry the
    #: person's own two-part labels (``TaxDue:<id>``, ``TaxRefund:<id>``): the return of the country whose returns
    #: answer to the two-part keys (``Country.legacy_return_keys``), kept on that country's record. Every other
    #: system's balances are in ``Person.tax_balances``.
    taxes_owed: float = 0.0
    tax_refund_due: float = 0.0

    def __init__(self, person: "Person", country: str):
        #: The person it belongs to.
        self.person = person
        #: The country's ISO 3166-1 alpha-2 code.
        self.country = country
        #: The person's contribution room under the country's account kinds (``account.rules.RoomState``), by the
        #: room's limit group or the kind's code.
        self.rooms: dict = {}
        #: The person's records in the country's public pension programs, by program:
        #: ``CoverageRecord`` or ``ResidenceRecord`` (:mod:`life_model.public_pension`).
        self.pension_records: dict[str, Any] = {}
        #: What the country's health system remembers about the person, kept across a move away and
        #: back: the U.S. ``"medicare_enrolled"`` month, for example.
        self.health: dict[str, Any] = {}
        #: The person's ``public_pensions`` entries of the household spec for this country's programs, by program,
        #: which the spec builder delivers here.
        self.pension_inputs: dict[str, Any] = {}
        #: The person's elections in the country's tax system (:meth:`elect` adds one).
        self.elections: list[ElectionTerm] = []
        #: Foreign tax the country's credit could not use, by credit category and the year it was paid:
        #: ``{category: {year: amount}}`` in the country's currency (:class:`~life_model.cross_border.ForeignTaxCredit`
        #: carries it back and forward).
        self.foreign_tax_carryovers: dict[str, dict[int, float]] = {}
        #: The credit limit a year left unused, ``{category: {year: amount}}``, for a later year's carryback.
        self.foreign_tax_unused_limits: dict[str, dict[int, float]] = {}

    def elect(
        self, name: str, value: Any = True, *, first_year: int | None = None, last_year: int | None = None
    ) -> ElectionTerm:
        """Make the election ``name`` for the tax years ``first_year`` to ``last_year`` (inclusive; None: open-ended).
        ``ValueError`` when the person already made it for one of those years."""
        term = ElectionTerm(name, value, first_year, last_year)
        if any(term.overlaps(made) for made in self.elections):
            raise ValueError(f"{getattr(self.person, 'name', None)} already made the {name!r} election for those years")
        self.elections.append(term)
        return term

    def election(self, name: str, year: int, default: Any = None) -> Any:
        """What the person chose in the election ``name`` for tax year ``year``; ``default`` when they did not make
        it."""
        return next((term.value for term in self.elections if term.name == name and term.covers(year)), default)

    def elections_in_effect(self) -> list[ElectionTerm]:
        """The person's elections as a household spec writes them: a pack's profile adds one its state implies."""
        return self.elections

    def on_year_end(self) -> None:
        """The year has ended and its taxes are settled: a pack's profile clears what it counted over the year (none
        here)."""

    def on_marriage(self, spouse: "Person") -> None:
        """The person married ``spouse``: a pack's profile updates the elections that follow a marriage (none here)."""

    def on_child(self, child: Any) -> None:
        """The person has ``child`` from now on (:meth:`Person.add_child <life_model.people.person.Person.add_child>`; not a child the
        household was built with): a pack's profile updates what goes by the family (nothing here)."""

    def on_widowhood_over(self) -> None:
        """The year of a spouse's death has ended: a pack's profile updates the elections that followed the marriage
        (none here)."""

    def __repr__(self) -> str:
        return f"CountryProfile({self.country!r}, person={getattr(self.person, 'name', None)!r})"


#: The kinds of :class:`Alias`.
PROFILE = "profile"
FILING_UNIT = "filing_unit"
FUNCTION = "function"


@dataclass(frozen=True)
class Alias:
    """One attribute name a pack installs on a neutral class: what it reads.

    Build one with :meth:`profile`, :meth:`filing_unit` or :meth:`function`.
    """

    #: :data:`PROFILE`, :data:`FILING_UNIT` or :data:`FUNCTION`.
    kind: str
    #: The profile or filing-unit attribute's name, or the function.
    target: Any
    #: Installed as a method (a filing-unit method, or the function itself) rather than a property.
    method: bool = False
    #: A function alias's setter, ``(obj, value) -> None`` (a property only); None: read-only.
    setter: Callable[[Any, Any], None] | None = None

    def __post_init__(self) -> None:
        if self.kind not in (PROFILE, FILING_UNIT, FUNCTION):
            raise ValueError(f"an alias's kind is profile, filing_unit or function, not {self.kind!r}")
        if self.kind == FUNCTION:
            if not callable(self.target):
                raise TypeError(f"a function alias needs a function, got {self.target!r}")
        elif not isinstance(self.target, str) or not self.target.isidentifier():
            raise TypeError(f"a {self.kind} alias names an attribute, got {self.target!r}")
        if self.setter is not None and (self.method or self.kind != FUNCTION):
            raise ValueError("only a function alias installed as a property takes a setter")
        if self.method and self.kind == PROFILE:
            raise ValueError("a profile alias is an attribute, not a method")

    @classmethod
    def profile(cls, attribute: str) -> "Alias":
        """The attribute ``attribute`` of the person's record for the pack's country (read and written)."""
        return cls(PROFILE, attribute)

    @classmethod
    def filing_unit(cls, name: str, *, method: bool = False) -> "Alias":
        """The attribute (or, with ``method``, the method) ``name`` of the payment unit's filing unit for the pack's
        country (``unit.coordinator.filing_unit(code).state``)."""
        return cls(FILING_UNIT, name, method=method)

    @classmethod
    def function(
        cls, function: Callable[..., Any], *, method: bool = False, setter: Callable[[Any, Any], None] | None = None
    ) -> "Alias":
        """``function(obj, ...)``: installed as the method itself with ``method``, else as a property (with
        ``setter``, a writable one)."""
        return cls(FUNCTION, function, method=method, setter=setter)


class AliasTable:
    """A pack's attribute names for neutral classes: ``{class name: {attribute: Alias}}``.

    Classes are named, not imported (``"Person"``, ``"Family"``, ``"PaymentUnit"``, ``"IncomeLedger"``), so a pack
    builds its table without importing the neutral classes.
    """

    def __init__(self, entries: Mapping[str, Mapping[str, Alias]]):
        table = {}
        for class_name, aliases in entries.items():
            for name, alias in aliases.items():
                if not isinstance(alias, Alias):
                    raise TypeError(f"{class_name}.{name}: an alias table holds Alias entries, got {alias!r}")
                if not name.isidentifier():
                    raise ValueError(f"{class_name}.{name!r} is not an attribute name")
            table[class_name] = MappingProxyType(dict(aliases))
        self._entries = MappingProxyType(table)

    def for_class(self, class_name: str) -> Mapping[str, Alias]:
        """The aliases for the class named ``class_name`` (empty when none)."""
        return self._entries.get(class_name, MappingProxyType({}))

    @property
    def class_names(self) -> tuple[str, ...]:
        """The classes the table gives names to."""
        return tuple(self._entries)

    def __repr__(self) -> str:
        return f"AliasTable({ {name: list(aliases) for name, aliases in self._entries.items()} })"


#: Values a read of a profile alias can give from a new record without making one: ones nobody changes in place.
_IMMUTABLE = (type(None), bool, int, float, complex, str, bytes, tuple, frozenset, Enum)

#: Each country's new record with no person, by ``(code, factory)``: the values a read without a record gives.
_BLANK: dict[tuple[str, Any], CountryProfile] = {}


def _blank_value(code: str, attribute: str) -> Any:
    """``attribute`` of a new record for country ``code``."""
    from ..countries import get_country

    factory = get_country(code).profile_factory or CountryProfile
    blank = _BLANK.get((code, factory))
    if blank is None:
        blank = _BLANK[(code, factory)] = factory(None, code)
    return copy.copy(getattr(blank, attribute))


def _profile_property(code: str, attribute: str) -> property:
    """``person.<attribute>`` of the person's record for ``code``: their profile when connected, else the record kept
    for a later connection. Without a record, a read of a value nobody changes in place gives a new record's value and
    keeps nothing; a container read or a write makes the record (``Person.country_record``)."""

    def get(self: Any) -> Any:
        profile = self._profiles.get(code)
        if profile is None:
            profile = self.country_record(code, make=False)
            if profile is None:
                value = _blank_value(code, attribute)
                if isinstance(value, _IMMUTABLE):
                    return value
                profile = self.country_record(code)
        return getattr(profile, attribute)

    def set_(self: Any, value: Any) -> None:
        setattr(self.country_record(code), attribute, value)

    return property(get, set_, doc=f"``{attribute}`` of the person's {code} record (``country_record({code!r})``).")


def _filing_unit_alias(code: str, name: str, method: bool) -> Any:
    """``unit.<name>`` of the payment unit's filing unit for ``code``: a method that calls it, or a property."""
    doc = f"The {code} filing unit's ``{name}`` (``coordinator.filing_unit({code!r}).state``)."
    if method:

        def call(self: Any, *args: Any, **kwargs: Any) -> Any:
            return getattr(self.coordinator.filing_unit(code).state, name)(*args, **kwargs)

        call.__name__ = call.__qualname__ = name
        call.__doc__ = doc
        return call

    def get(self: Any) -> Any:
        return getattr(self.coordinator.filing_unit(code).state, name)

    return property(get, doc=doc)


def _attribute(code: str, alias: Alias) -> Any:
    """What ``alias`` of country ``code`` installs on a class."""
    if alias.kind == PROFILE:
        return _profile_property(code, alias.target)
    if alias.kind == FILING_UNIT:
        return _filing_unit_alias(code, alias.target, alias.method)
    if alias.method:
        return alias.target
    return property(alias.target, alias.setter, doc=alias.target.__doc__)


#: Every installed alias, by ``(class, name)``: the country that installed it and the alias.
_INSTALLED: dict[tuple[type, str], tuple[str, Alias]] = {}


def install_aliases(cls: type, class_name: str, country: Any) -> None:
    """Install ``country``'s aliases for ``class_name`` on ``cls``. A name that is already an attribute of ``cls`` or
    another country's alias raises a ValueError (which refuses the registration) before anything is installed; the
    same country installs its own again."""
    table = country.aliases
    if table is None:
        return
    aliases = table.for_class(class_name)
    for name in aliases:
        owner = _INSTALLED.get((cls, name))
        if owner is not None and owner[0] != country.code:
            raise ValueError(f"country {country.code}: {class_name}.{name} is already {owner[0]}'s alias")
        if owner is None and hasattr(cls, name):
            raise ValueError(f"country {country.code}: {class_name}.{name} is already a {class_name} attribute")
    for name, alias in aliases.items():
        setattr(cls, name, _attribute(country.code, alias))
        _INSTALLED[(cls, name)] = (country.code, alias)


def installed_alias(cls: type, name: str) -> "tuple[str, Alias] | None":
    """The country and the :class:`Alias` behind ``cls.<name>``, or None when it is not an alias."""
    return _INSTALLED.get((cls, name))


def accepts_aliases(cls: type) -> type:
    """Let every registered country, and each one registered later, install its aliases for ``cls`` (by its name).
    Called once a neutral class is defined; returns ``cls``."""
    from ..countries import on_register

    on_register(lambda country: install_aliases(cls, cls.__name__, country))
    return cls
