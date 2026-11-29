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

The container starts empty. Plan 37 moves the U.S. state into the U.S. profile, behind properties
with the old names; a country pack may then supply its own profile class.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .person import Person

__all__ = ["CountryProfile"]


class CountryProfile:
    """One country's part of a person (empty until Plan 37)."""

    def __init__(self, person: "Person", country: str):
        #: The person it belongs to.
        self.person = person
        #: The country's ISO 3166-1 alpha-2 code.
        self.country = country

    def __repr__(self) -> str:
        return f"CountryProfile({self.country!r}, person={self.person.name!r})"
