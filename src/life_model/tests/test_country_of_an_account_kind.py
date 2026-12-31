# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An account of a kind that one country has (a U.S. ``401k``) is in that country wherever its owner lives, and in no other."""

import unittest

from ..spec.extract import _Extractor
from ..spec.validate import validate_spec
from .spec_helpers import minimal
from .stub_countries import stub_fx_config
from .test_spec_country_hooks import build, register_fragments, spec_with

KINDS = {
    "401k": {"pretax_balance": 1000},
    "traditional_ira": {"balance": 1000},
    "roth_ira": {"balance": 1000},
    "hsa": {"balance": 1000, "coverage": "individual"},
    "inherited_pretax": {"balance": 1000, "decedent_name": "Dan", "years": 10},
    "inherited_roth": {"balance": 1000, "decedent_name": "Dan", "years": 10},
}
BANK = {"kind": "bank", "id": "bank", "balance": 50000, "interest_pct": 0, "currency": "ZZD"}


class TestAUSAccountKind(unittest.TestCase):
    def setUp(self):
        register_fragments(self)

    def test_of_somebody_who_lives_elsewhere(self):
        for kind, fields in KINDS.items():
            with self.subTest(kind=kind):
                spec = spec_with({"accounts": [BANK, {"kind": kind, "id": "us", **fields}]})
                self.assertEqual([f for f in validate_spec(spec, config=stub_fx_config()) if f.level == "error"], [])
                model = build(spec)
                account = model.household.items["us"]
                self.assertEqual((account.jurisdiction.country, account.currency), ("US", "USD"))
                self.assertEqual(_Extractor(model).situs(account), {"country": "US"})

    def test_an_account_opened_by_an_event(self):
        ira = {"kind": "traditional_ira", "id": "us", "balance": 0}
        event = {"action": "add_account", "person": "rae", "at": {"year": 2026, "month": 2}, "account": ira}
        model = build(spec_with({"accounts": [BANK]}, events=[event]))
        for _ in range(2):
            model.step()
        self.assertEqual(model.household.items["us"].currency, "USD")

    def test_the_exchange_rate_it_needs_is_asked_for(self):
        ira = {"kind": "traditional_ira", "id": "us", "balance": 0}
        for accounts, expected in (([BANK], []), ([BANK, ira], ["people[0].accounts[1]"])):
            spec = spec_with({"accounts": accounts})
            spec.meta.default_country = "ZZ"
            found = [f.path for f in validate_spec(spec) if f.code == "missing_fx_pair"]
            self.assertEqual(found, expected)

    def test_no_other_country_has_the_kind(self):
        for kind, fields in KINDS.items():
            with self.subTest(kind=kind):
                spec = spec_with({"accounts": [BANK, {"kind": kind, "country": "ZZ", **fields}]})
                found = [f for f in validate_spec(spec, config=stub_fx_config()) if f.code == "account_kind_country"]
                self.assertEqual([(f.path, f.level) for f in found], [("people[0].accounts[1].country", "error")])
                self.assertIn(f"a {kind} is an account of United States (US), not of Zedland (ZZ)", found[0].message)

    def test_a_us_household_says_nothing_new(self):
        for country in ({}, {"country": "US"}):
            spec = minimal(accounts=[{"kind": "bank", "balance": 1}, {"kind": "roth_ira", "balance": 1, **country}])
            self.assertEqual([f for f in validate_spec(spec) if f.level == "error"], [])


if __name__ == "__main__":
    unittest.main()
