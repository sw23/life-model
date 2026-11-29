# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""``Jurisdiction`` (a country and, optionally, one of its regions) and ``Citizenship``.

The engine calls the sub-national part a *region*; the household spec never does. Each country
names its own region field (``state`` for the U.S.), declared by its pack in
:mod:`life_model.countries`, which also parses user input into a ``Jurisdiction``
(:func:`life_model.countries.parse_jurisdiction`). A ``Jurisdiction`` stores the pack's codes as
given and does not consult the registry.

A :class:`Citizenship` is one entry of a person's dated citizenship set (Plan 36-D3): a country, the
month it starts (None: held from before the run) and its kind, ``"citizen"`` or
``"permanent_resident"`` (a U.S. green card, which makes its holder a U.S. tax resident).
"""

import re
from dataclasses import dataclass
from functools import total_ordering
from typing import Literal

__all__ = ["CITIZENSHIP_KINDS", "Citizenship", "Jurisdiction"]

#: The kinds of :class:`Citizenship`.
CITIZENSHIP_KINDS = ("citizen", "permanent_resident")

_YEAR_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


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
        _check_country(self.country)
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


def _check_country(code: object) -> None:
    if not (isinstance(code, str) and len(code) == 2 and code.isascii() and code.isalpha() and code.isupper()):
        raise ValueError(f"a country code is two uppercase letters (ISO 3166-1 alpha-2), got {code!r}")


@dataclass(frozen=True)
class Citizenship:
    """A citizenship (or permanent residence) held from ``start`` on.

    Args:
        country: ISO 3166-1 alpha-2 code. Like :class:`Jurisdiction`, only its shape is checked here;
            ``Person`` checks it against the country registry.
        start: ``"YYYY-MM"``, the month it is acquired (naturalization), or None for one held from
            before the run.
        kind: ``"citizen"`` (the default) or ``"permanent_resident"``.
    """

    country: str
    start: str | None = None
    kind: Literal["citizen", "permanent_resident"] = "citizen"

    def __post_init__(self) -> None:
        _check_country(self.country)
        if self.start is not None and not (isinstance(self.start, str) and _YEAR_MONTH.match(self.start)):
            raise ValueError(f"a citizenship start is a 'YYYY-MM' month or None, got {self.start!r}")
        if self.kind not in CITIZENSHIP_KINDS:
            raise ValueError(f"a citizenship kind is one of {CITIZENSHIP_KINDS}, got {self.kind!r}")

    def held_at(self, year: int, month: int = 12) -> bool:
        """Whether it is held in ``year``-``month``."""
        if self.start is None:
            return True
        start_year, start_month = (int(part) for part in self.start.split("-"))
        return (year, month) >= (start_year, start_month)
