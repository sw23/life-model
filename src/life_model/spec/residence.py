# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Where a spec person lives: the country of a residence that names none, and the residences of the run.

A residence of ``people[].residency`` or a move given without ``country`` is in the household's default country
(``meta.default_country``, else the registry's :func:`~life_model.countries.default_country`). A region field that a
fragment keeps in its legacy placement (the U.S. ``people[].residency[].state``) names its own country instead, so
``state: CA`` is California under any default whose region field is not ``state``; any other region field goes with its
``country`` or with a default country that uses it. ``meta.default_state`` fills the region of a residence in the
country whose fragment keeps that field. A residence without ``country`` whose region field both the household default
and another country's legacy placement claim is ambiguous (:func:`ambiguous_region`): the validator asks for its
``country``.

:func:`residences` reads a person's ``residency`` as the run does: the residence in the first month, then the moves
after it.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..countries import default_country, get_country, known_countries
from . import fragments

__all__ = [
    "SpecResidence",
    "ambiguous_region",
    "default_region_country",
    "household_default",
    "legacy_owner",
    "records_countries",
    "region_owner",
    "residence_country",
    "residences",
    "start_month",
]

#: ``legacy_owner``'s answers, by path; emptied whenever a fragment registers or leaves.
_OWNERS: dict[str, str | None] = {}
fragments.on_change(_OWNERS.clear)


def household_default(meta: Any) -> str:
    """The household's default country: ``meta.default_country`` when it is registered, else the registry's."""
    code = getattr(meta, "default_country", None) if not isinstance(meta, Mapping) else meta.get("default_country")
    if code is not None and code in {c.code for c in known_countries()}:
        return code
    return default_country()


def legacy_owner(path: str) -> str | None:
    """The country whose fragment keeps the spec field ``path`` (``"meta.default_state"``) in its legacy placement, or
    None. At most one does: a fragment repeating another's legacy field is refused at registration."""
    if path not in _OWNERS:
        found = (f.country for f in fragments.fragments() if f.country is not None and path in f.legacy_fields)
        _OWNERS[path] = next(found, None)
    return _OWNERS[path]


def residence_country(country: str | None, regions: Mapping[str, Any], default: str) -> str:
    """The country of a residence given as ``country`` plus the region fields in ``regions`` (any mapping holding them,
    such as a spec person's data): ``country`` when given; else ``default``, unless a region field is given that
    ``default`` does not use and a fragment keeps in its legacy placement, which names that fragment's country."""
    if country is not None:
        return country
    names = {c.region_field for c in known_countries() if c.region_field is not None}
    given = [name for name in names if regions.get(name) is not None]
    if not given or get_country(default).region_field in given:
        return default
    owners = {owner for name in given if (owner := region_owner(name)) is not None}
    return owners.pop() if len(owners) == 1 else default


def ambiguous_region(country: str | None, regions: Mapping[str, Any], default: str) -> tuple[str, str] | None:
    """``(default, owner)`` when a residence given without ``country`` names a region field that both ``default`` uses
    and another country's fragment keeps in its legacy placement (``state: WA`` under a default whose region field is
    also ``state``, while the U.S. keeps it for its residences), else None."""
    if country is not None:
        return None
    field = get_country(default).region_field
    if field is None or regions.get(field) is None:
        return None
    owner = region_owner(field)
    return (default, owner) if owner is not None and owner != default else None


def region_owner(name: str) -> str | None:
    """The country a residence's region field ``name`` names when the residence gives no ``country``: the one whose
    fragment keeps ``people[].residency[].<name>`` in its legacy placement (``state``: the U.S.), or None."""
    return legacy_owner(f"people[].residency[].{name}")


@dataclass(frozen=True)
class SpecResidence:
    """One residence a spec person has during the run."""

    #: Its first month (``model.month_index``): the run's, for the first residence.
    month: int
    #: The country it is in (as written: it may be unknown).
    country: str
    #: The region fields it gives.
    regions: dict[str, str] = field(default_factory=dict)
    #: Its index in ``residency``; None for the household default (no entry covers the first month).
    index: int | None = None

    def path(self, person: int) -> str:
        """Its spec path, for ``people[person]``."""
        return f"people[{person}]" if self.index is None else f"people[{person}].residency[{self.index}]"


def start_month(meta: Any) -> int:
    """The run's first month (``model.month_index``): ``meta.start``, else January of ``start_year``."""
    from ..model import month_index

    if meta.start is None:
        return month_index(meta.start_year, 1)
    year, month = (int(part) for part in meta.start.split("-"))
    return month_index(year, month)


def residences(person: Any, meta: Any) -> list[SpecResidence]:
    """The residences of a spec person from the run's first month on, in order: the last entry of ``residency`` that
    starts by then (one without ``from`` does), else the household's default country, and each entry after it. An entry
    that a later one replaces before the run starts is left out."""
    return residences_since(person, meta, start_month(meta))


def residences_since(person: Any, meta: Any, first: int) -> list[SpecResidence]:
    """:func:`residences` from the month ``first`` (``model.month_index``) on, which can be one before the run."""
    from ..model import month_index

    default = household_default(meta)
    found = [SpecResidence(first, default)]
    for k, entry in enumerate(person.residency or ()):
        regions = fragments.region_values(entry)
        month = first
        if entry.from_ is not None:
            month = max(first, month_index(*(int(part) for part in entry.from_.split("-"))))
        if month == first:
            found.clear()
        found.append(SpecResidence(month, residence_country(entry.country, regions, default), regions, k))
    return found


def records_countries(records: Any) -> list[str]:
    """The countries whose tax documents a year's actual records hold (``ActualRecords.documents``), sorted."""
    given = {type(document) for document in records.documents}
    return sorted(f.country for f in fragments.fragments() if f.country is not None and given & set(f.documents))


def default_region_country() -> str | None:
    """The country whose residences without a region take ``meta.default_state`` (the fragment's that keeps it), or
    None."""
    return legacy_owner("meta.default_state")
