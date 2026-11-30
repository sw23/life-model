# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The country of a spec residence that names none.

A person, a dated residency entry or a move given without ``country`` is in the household's default country
(``meta.default_country``, else the registry's :func:`~life_model.countries.default_country`). A region field that a
fragment keeps in its legacy placement (the U.S. ``people[].state``) names its own country instead, so ``state: CA``
is California whatever the default; any other region field goes with its ``country`` or with a default country that
uses it. A bare ``[YYYY-MM, region]`` residency pair is in the country of the fragment that keeps ``people[].residency``
in its legacy placement, and ``meta.default_state`` fills the region of a residence in the country whose fragment
keeps that field.
"""

from collections.abc import Mapping
from typing import Any

from ..countries import default_country, get_country, known_countries
from . import fragments

__all__ = ["default_region_country", "household_default", "legacy_owner", "pair_country", "residence_country"]


def household_default(meta: Any) -> str:
    """The household's default country: ``meta.default_country`` when it is registered, else the registry's."""
    code = getattr(meta, "default_country", None) if not isinstance(meta, Mapping) else meta.get("default_country")
    if code is not None and code in {c.code for c in known_countries()}:
        return code
    return default_country()


def legacy_owner(path: str) -> str | None:
    """The country whose fragment keeps the spec field ``path`` (``"people[].state"``) in its legacy placement, or
    None."""
    for fragment in fragments.fragments():
        if fragment.country is not None and path in fragment.legacy_fields:
            return fragment.country
    return None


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


def pair_country(default: str) -> str:
    """The country of a bare ``[YYYY-MM, region]`` residency pair: the fragment's that keeps ``people[].residency`` in
    its legacy placement (else ``default``)."""
    return legacy_owner("people[].residency") or default


def default_region_country() -> str | None:
    """The country whose residences without a region take ``meta.default_state`` (the fragment's that keeps it), or
    None."""
    return legacy_owner("meta.default_state")
