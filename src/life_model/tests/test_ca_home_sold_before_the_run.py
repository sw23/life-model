# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A home somebody lived in and sold before the run is a fact of the person (``canada.last_lived_in_own_home``): every test of a
first-time buyer reads it, also for somebody without a registered account.

The tests look at the year and the four before it: Income Tax Act, s.146.6(1) (opening an FHSA), 146.01(1) (the Home Buyers'
Plan) and 118.05(1) (the home buyers' amount)."""

import unittest

import yaml

from ..api import build
from ..spec import dumps, loads, spec_from_model
from ..spec.validate import validate_spec
from .test_ca_accounts import account
from .test_ca_first_home import FHSA, OLD_FHSA, buy, hbp, saver
from .test_ca_home_buyers_amount import buy as buys
from .test_ca_home_buyers_amount import claimed, household


def sold(spec: dict, **years: int) -> dict:
    """``spec`` with the last year each person lived in a home sold before the run."""
    entries = [{"person": person, "year": year} for person, year in years.items()]
    return spec | {"canada": {"last_lived_in_own_home": entries}}


def errors(spec) -> list:
    return [(one.path, one.code) for one in validate_spec(spec) if one.level == "error"]


class TestWithoutARegisteredAccount(unittest.TestCase):
    def test_the_home_buyers_amount(self):
        # A home bought in May 2026: the amount needs none lived in since January 2022.
        for year, amount in ((2021, 10_000), (2022, 0), (2025, 0)):
            with self.subTest(year=year):
                self.assertEqual(claimed(sold(household(buys()), pat=year))["pat"], amount)

    def test_a_spouses_counts_against_both(self):
        for year, claims in ((2021, {"pat": 10_000, "robin": 0}), (2024, {"pat": 0, "robin": 0})):
            with self.subTest(year=year):
                self.assertEqual(claimed(sold(household(buys(joint=True), robin=60_000), robin=year)), claims)

    def test_an_fhsa_opened_in_the_run(self):
        opening = {"action": "add_account", "person": "pat", "at": {"year": 2027}, "account": {**FHSA, "balance": 0}}
        for year, refused in ((2022, []), (2023, [("events[0].account", "fhsa_cannot_open")])):
            with self.subTest(year=year):
                self.assertEqual(errors(sold(saver(end=2027, events=[opening]), pat=year)), refused)

    def test_it_is_saved(self):
        spec = sold(household(end=2028), pat=2025)
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        saves = [spec_from_model(model)]
        for _ in range(12):
            model.step()
        saves.append(spec_from_model(model))
        for saved in saves:
            again = loads(dumps(saved))
            self.assertEqual([(one.person, one.year) for one in again.canada.last_lived_in_own_home], [("pat", 2025)])
            self.assertEqual(errors(again), [])
        for year, amount in ((2028, 0), (2030, 10_000)):
            later = saves[-1].model_dump(mode="json", by_alias=True, exclude_none=True)
            later["meta"]["end_year"] = year
            later["events"] = [buys(year=year)]
            with self.subTest(year=year):
                self.assertEqual(claimed(later, year)["pat"], amount)

    def test_nothing_is_written_for_nobody(self):
        model = build(yaml.safe_dump(household()), seed=1)
        model.step()
        block = spec_from_model(model).canada
        self.assertIsNone(None if block is None else block.last_lived_in_own_home)


class TestThePlans(unittest.TestCase):
    CODE = "first_home_withdrawal_not_qualifying"

    def test_the_home_buyers_plan(self):
        for year, refused in ((2021, []), (2022, [("events[0]", self.CODE)])):
            with self.subTest(year=year):
                spec = saver(account("rrsp", balance=70_000), OLD_FHSA, events=[hbp(4, 60_000), buy()])
                self.assertEqual(errors(sold(spec, pat=year)), refused)


if __name__ == "__main__":
    unittest.main()
