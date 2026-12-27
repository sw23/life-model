# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The country of a spec residence that names none.

A person, a dated residency entry or a move given without ``country`` is in the household's default country
(``meta.default_country``, else the registry's :func:`~life_model.countries.default_country`). A region field that a
fragment keeps in its legacy placement (the U.S. ``people[].state``) names its own country instead, so ``state: CA``
is California under any default whose region field is not ``state``; any other region field goes with its ``country``
or with a default country that uses it. A bare ``[YYYY-MM, region]`` residency pair is in the country of the fragment that keeps ``people[].residency``
in its legacy placement, and ``meta.default_state`` fills the region of a residence in the country whose fragment
keeps that field. A residence without ``country`` whose region field both the household default and another country's
legacy placement claim is ambiguous (:func:`ambiguous_region`): the validator asks for its ``country``.
"""

from collections.abc import Mapping
from typing import Any

from ..countries import default_country, get_country, known_countries
from . import fragments

__all__ = [
    "ambiguous_region",
    "default_region_country",
    "household_default",
    "legacy_owner",
    "pair_country",
    "records_countries",
    "residence_country",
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
    """The country whose fragment keeps the spec field ``path`` (``"people[].state"``) in its legacy placement, or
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
    owners = {owner for name in given if (owner := legacy_owner(f"people[].{name}")) is not None}
    return owners.pop() if len(owners) == 1 else default


def ambiguous_region(country: str | None, regions: Mapping[str, Any], default: str) -> tuple[str, str] | None:
    """``(default, owner)`` when a residence given without ``country`` names a region field that both ``default`` uses
    and another country's fragment keeps in its legacy placement (``state: WA`` under a default whose region field is
    also ``state``, while the U.S. keeps ``people[].state``), else None."""
    if country is not None:
        return None
    field = get_country(default).region_field
    if field is None or regions.get(field) is None:
        return None
    owner = legacy_owner(f"people[].{field}")
    return (default, owner) if owner is not None and owner != default else None


def pair_country(default: str) -> str:
    """The country of a bare ``[YYYY-MM, region]`` residency pair: the fragment's that keeps ``people[].residency`` in
    its legacy placement (else ``default``)."""
    return legacy_owner("people[].residency") or default


def records_countries(records: Any) -> list[str]:
    """The countries whose tax documents a year's actual records hold (``ActualRecords.documents``), sorted."""
    given = {type(document) for document in records.documents}
    return sorted(f.country for f in fragments.fragments() if f.country is not None and given & set(f.documents))


def default_region_country() -> str | None:
    """The country whose residences without a region take ``meta.default_state`` (the fragment's that keeps it), or
    None."""
    return legacy_owner("meta.default_state")
