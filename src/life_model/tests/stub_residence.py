# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Test fixture: a stub country, Stubland (``ZZ``), whose region field is ``district``, with a spec fragment.

``register_stubland(case)`` registers the country and its spec fragment for one test and removes both in the
test's cleanup.
"""

import unittest

from ..countries import Country, register_country, unregister_country
from ..currency import Currency
from ..spec import fragments as fr

STUBLAND = Country(
    code="ZZ",
    name="Stubland",
    currency=Currency("ZZD", "Z$", 2),
    region_field="district",
    regions=frozenset({"N", "S"}),
    region_aliases={"NORTH": "N"},
)


def stubland_fragment() -> fr.SpecFragment:
    return fr.SpecFragment(country="ZZ")


def register_stubland(case: unittest.TestCase) -> Country:
    """Register Stubland and its fragment until ``case`` cleans up."""
    register_country(STUBLAND, test_only=True)
    case.addCleanup(unregister_country, "ZZ")
    fr.register_fragment(stubland_fragment(), test_only=True)
    case.addCleanup(fr.unregister_fragment, "ZZ")
    return STUBLAND
