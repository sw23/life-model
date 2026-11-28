# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``Jurisdiction``: a country and, optionally, one of its regions.

The engine calls the sub-national part a *region*; the household spec never does. Each country
names its own region field (``state`` for the U.S.), declared by its pack in
:mod:`life_model.countries`, which also parses user input into a ``Jurisdiction``
(:func:`life_model.countries.parse_jurisdiction`). A ``Jurisdiction`` stores the pack's codes as
given and does not consult the registry.
"""

from dataclasses import dataclass
from functools import total_ordering

__all__ = ["Jurisdiction"]


@total_ordering
@dataclass(frozen=True)
class Jurisdiction:
    """A country (ISO 3166-1 alpha-2 code) and an optional region code from that country's pack.

    Jurisdictions are hashable and ordered by country, then region (a country-level jurisdiction,
    ``region=None``, sorts before that country's regions). ``str()`` is the ISO 3166-2 form
    (``"US-CA"``, or ``"US"`` with no region): for output and logs only, never parsed from user input.
    """

    country: str
    region: str | None = None

    def __post_init__(self) -> None:
        if not (
            isinstance(self.country, str)
            and len(self.country) == 2
            and self.country.isascii()
            and self.country.isalpha()
            and self.country.isupper()
        ):
            raise ValueError(f"a country code is two uppercase letters (ISO 3166-1 alpha-2), got {self.country!r}")
        if self.region is not None and not (isinstance(self.region, str) and self.region):
            raise ValueError(f"a region code is a non-empty string or None, got {self.region!r}")

    def _key(self) -> tuple[str, int, str]:
        return (self.country, 0 if self.region is None else 1, self.region or "")

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Jurisdiction):
            return NotImplemented
        return self._key() < other._key()

    def __str__(self) -> str:
        return self.country if self.region is None else f"{self.country}-{self.region}"
