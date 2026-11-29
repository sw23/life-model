# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``CountryProfile``: the per-person state one country keeps (Plan 35 D19).

Some state belongs to one country but follows a person across years: carryforwards, registered-plan
room, a public-pension record, elections. It lives in ``person.profile(cc)``, not in attributes on
``Person``. A person gets a profile for every country they connect to (a residence or a citizenship
today; accounts and jobs from Plan 36.6), and keeps it after they leave, so the state is still there
when they come back.

A country pack supplies its profile class as ``Country.profile_factory`` (``(person, code) -> profile``);
without one a profile is this empty container. The U.S. pack's is
:class:`~life_model.countries.us.profile.USProfile` (Plan 37-D9), which holds the U.S. tax state that
``Person`` still exposes under its old attribute names.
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
        #: room's limit group or the kind's code (Plan 38-D1).
        self.rooms: dict = {}
        #: The person's records in the country's public pension programs (Plan 38-D3), by program:
        #: ``CoverageRecord`` or ``ResidenceRecord`` (:mod:`life_model.public_pension`).
        self.pension_records: dict[str, Any] = {}
        #: What the country's health system remembers about the person (Plan 38-D4), kept across a move away and
        #: back: the U.S. ``"medicare_enrolled"`` month, for example.
        self.health: dict[str, Any] = {}

    def __repr__(self) -> str:
        return f"CountryProfile({self.country!r}, person={self.person.name!r})"
