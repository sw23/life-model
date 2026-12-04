# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Canada's provinces and territories: the region table of the ``province`` field.

All thirteen codes validate, so a spec can name any of them. Only a province with a tax pack can be lived in: its
:attr:`Province.tax_feature` names the feature whose part figures its tax (Ontario's is ``ontario_tax``). A
residence anywhere else is an error naming the missing pack (:class:`~life_model.countries.UnknownRegionError`
at run time, ``unknown_region`` from the validator); it never falls back to another province's rules. Quebec has
its own return and pension plan, so it needs more than a provincial pack.
"""

from dataclasses import dataclass

from .. import UnknownRegionError

__all__ = ["PROVINCES", "PROVINCE_CODES", "Province", "province", "require_pack"]


@dataclass(frozen=True)
class Province:
    """One province or territory: its two-letter code, name and kind, and the feature that figures its tax (None:
    the pack has no tax pack for it yet)."""

    code: str
    name: str
    kind: str = "province"
    tax_feature: str | None = None


#: The provinces and territories, by code.
PROVINCES: dict[str, Province] = {
    p.code: p
    for p in (
        Province("AB", "Alberta"),
        Province("BC", "British Columbia"),
        Province("MB", "Manitoba"),
        Province("NB", "New Brunswick"),
        Province("NL", "Newfoundland and Labrador"),
        Province("NS", "Nova Scotia"),
        Province("NT", "Northwest Territories", kind="territory"),
        Province("NU", "Nunavut", kind="territory"),
        Province("ON", "Ontario", tax_feature="ontario_tax"),
        Province("PE", "Prince Edward Island"),
        Province("QC", "Quebec"),
        Province("SK", "Saskatchewan"),
        Province("YT", "Yukon", kind="territory"),
    )
}
#: The region codes of the ``province`` field.
PROVINCE_CODES = frozenset(PROVINCES)


def province(code: str) -> Province:
    """The province or territory ``code``."""
    return PROVINCES[code]


def require_pack(code: str | None) -> Province:
    """The province ``code`` if the pack can tax a resident of it.

    Raises:
        UnknownRegionError: no province was given, or the province has no tax pack (the message names it and the
            provinces that have one).
    """
    packed = ", ".join(f"{p.name} ({p.code})" for p in PROVINCES.values() if p.tax_feature)
    if code is None:
        raise UnknownRegionError(f"a Canadian residence needs a province: the tax packs are {packed}")
    found = PROVINCES.get(code)
    if found is None:
        raise UnknownRegionError(f"unknown Canadian province {code!r} (known: {', '.join(sorted(PROVINCES))})")
    if found.tax_feature is None:
        raise UnknownRegionError(
            f"Canada has no tax pack for {found.name} ({found.code}) yet, only for {packed}: a resident there "
            "cannot be simulated"
        )
    return found
