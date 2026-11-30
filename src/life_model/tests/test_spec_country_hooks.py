# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The spec builder's country hooks, proved with the stub countries ZZ and ZY.

Each test registers ZZ and ZY and, through the public registration API, spec fragments of its own for them
(:func:`register_fragments`): a person block each (``people[].zedland``, ``people[].whyland``).

* **Country blocks.** A person's block reaches their profile for its country (``CountryProfile.spec_block``) when
  the household is built, connecting the country; the extractor reads it back; a fragment check sees it.
"""

import unittest
import warnings

from ..spec import fragments, loads
from ..spec import schema as s
from ..spec.builder import build_model
from ..spec.extract import _Extractor
from ..spec.validate import Finding, validate_spec
from .stub_countries import register_zy, register_zz, stub_fx_config


class ZedlandBlock(s.SpecModel):
    """Zedland fields of a person."""

    flat_monthly: float = s.spec_field(0.0, description="A flat monthly amount.", unit="money/month", ge=0)


class WhylandBlock(s.SpecModel):
    """Whyland fields of a person."""

    residence_years_before_run: float = s.spec_field(
        0.0, description="Years lived in Whyland before the run.", unit="years", ge=0
    )


#: The most ``people[].zedland.flat_monthly`` may be before the ZZ check below reports it.
FLAT_LIMIT = 1_000.0


def check_zedland(spec, config) -> list:
    """The ZZ fragment's check: a flat amount above :data:`FLAT_LIMIT` is an error."""
    return [
        Finding("error", f"people[{i}].zedland.flat_monthly", "too much", code="zz_flat_too_high")
        for i, person in enumerate(spec.people)
        if person.zedland is not None and person.zedland.flat_monthly > FLAT_LIMIT
    ]


def register_fragments(case: unittest.TestCase, *, zz: dict | None = None, zy: dict | None = None) -> None:
    """Register ZZ and ZY, each with a test fragment (its account kinds, its block, and ``zz`` / ``zy``'s extra
    ``SpecFragment`` fields), until ``case`` cleans up."""
    register_zz(case)
    register_zy(case)
    zz_fields = {
        "account_kinds": ("zz_tfsa",),
        "person_block": ZedlandBlock,
        "block_field": "zedland",
        "checks": (check_zedland,),
    }
    zy_fields = {"account_kinds": ("zy_rrsp",), "person_block": WhylandBlock, "block_field": "whyland"}
    for country, extra in (("ZZ", {**zz_fields, **(zz or {})}), ("ZY", {**zy_fields, **(zy or {})})):
        fragments.register_fragment(fragments.SpecFragment(country=country, **extra), test_only=True)
        case.addCleanup(fragments.unregister_fragment, country)


SPEC = """
meta: {name: hooks, start_year: 2026, end_year: 2027}
people:
  - id: rae
    name: Rae
    age: 64
    birth: '1962-01'
    retirement_age: 60
    country: ZZ
    spending: {amount_annual: 6000, growth_pct: 0}
    accounts:
      - {kind: bank, id: bank, company: ZZ Bank, balance: 50000, interest_pct: 0, currency: ZZD}
"""


def spec_with(person: dict | None = None, events: list | None = None):
    """:data:`SPEC` with ``person`` merged into its person and ``events`` added."""
    data = loads(SPEC).model_dump(mode="json", by_alias=True, exclude_none=True)
    data["people"][0].update(person or {})
    if events:
        data["events"] = events
    return s.HouseholdSpec.model_validate(data)


def build(spec):
    """The model of ``spec`` (validated, with the stub exchange rates and strict checks)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = build_model(spec, seed=1, config=stub_fx_config())
    model.checks = "strict"
    return model


def errors(spec) -> list[str]:
    return [f.code for f in validate_spec(spec) if f.level == "error"]


class TestCountryBlocks(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    def test_each_block_reaches_its_countrys_profile(self):
        spec = spec_with({"zedland": {"flat_monthly": 100}, "whyland": {"residence_years_before_run": 12}})
        self.assertEqual(errors(spec), [])
        rae = build(spec).household.people["rae"]
        self.assertEqual(rae.profile("ZZ").spec_block, ZedlandBlock(flat_monthly=100))
        self.assertEqual(rae.profile("ZY").spec_block, WhylandBlock(residence_years_before_run=12))

    def test_a_block_connects_its_country(self):
        rae = build(spec_with({"whyland": {"residence_years_before_run": 3}})).household.people["rae"]
        self.assertEqual(list(rae.profiles), ["ZZ", "ZY"])
        self.assertIsNone(rae.profile("ZZ").spec_block)

    def test_no_block_no_profile(self):
        rae = build(spec_with()).household.people["rae"]
        self.assertNotIn("ZY", rae.profiles)
        self.assertIsNone(rae.profile("ZZ").spec_block)

    def test_the_extractor_reads_the_blocks_back(self):
        # The extractor's person blocks (the whole spec's economy is the test's ad hoc exchange-rate scenario).
        spec = spec_with({"zedland": {"flat_monthly": 100}, "whyland": {"residence_years_before_run": 12}})
        model = build(spec)
        blocks = _Extractor(model).country_blocks(model.household.people["rae"])
        self.assertEqual(blocks, {"zedland": spec.people[0].zedland, "whyland": spec.people[0].whyland})

    def test_a_fragment_check_sees_the_block(self):
        self.assertIn("zz_flat_too_high", errors(spec_with({"zedland": {"flat_monthly": FLAT_LIMIT + 1}})))
        self.assertNotIn("zz_flat_too_high", errors(spec_with({"zedland": {"flat_monthly": FLAT_LIMIT}})))


if __name__ == "__main__":
    unittest.main()
