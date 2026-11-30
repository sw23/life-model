# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``CountryProfile``: the per-person state one country keeps.

Some state belongs to one country but follows a person across years: carryforwards, registered-plan
room, a public-pension record, elections. It lives in ``person.profile(cc)``, not in attributes on
``Person``. A person gets a profile for every country they connect to (a residence, a citizenship,
or an account or job that names the country), and keeps it after they leave, so the state is still there
when they come back.

A country pack supplies its profile class as ``Country.profile_factory`` (``(person, code) -> profile``);
without one a profile is this empty container. The U.S. pack's is
:class:`~life_model.countries.us.profile.USProfile`, which holds the U.S. tax state that
``Person`` also exposes under its legacy attribute names.

A person's block of a country's fields in the household spec (``people[].canada``) is delivered to their profile
for that country as :attr:`CountryProfile.spec_block` when the household is built, where the pack reads it.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .person import Person

__all__ = ["CountryProfile"]


class CountryProfile:
    """One country's part of a person (a pack subclasses it for its own state)."""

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
        #: The person's block of this country's fields in the household spec (``people[].<block_field>``, the
        #: country fragment's ``person_block`` model), which the spec builder delivers here; None without one.
        self.spec_block: Any = None
        #: The person's elections in the country's tax system, by name (``True`` when made): a foreign income
        #: exclusion, a treaty election that makes a foreign account deferred.
        self.elections: dict[str, Any] = {}
        #: Foreign tax the country's credit could not use, by credit category and the year it was paid:
        #: ``{category: {year: amount}}`` in the country's currency (:class:`~life_model.cross_border.ForeignTaxCredit`
        #: carries it back and forward).
        self.foreign_tax_carryovers: dict[str, dict[int, float]] = {}
        #: The credit limit a year left unused, ``{category: {year: amount}}``, for a later year's carryback.
        self.foreign_tax_unused_limits: dict[str, dict[int, float]] = {}

    def __repr__(self) -> str:
        return f"CountryProfile({self.country!r}, person={self.person.name!r})"
