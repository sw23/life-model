# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A pension whose owner dies before its start pays the surviving spouse ``survivor_pct`` of the benefit, and so of a lump sum the
plan states."""

import unittest
import warnings

from ..spec import build_household, spec_from_model
from .spec_helpers import fixture_config, minimal, spec_of


def _built(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_household(spec_of(data), config=fixture_config(), seed=1)


def _widow(survivor_pct: float | None, stated: float | None = 200000) -> dict:
    data = minimal(age=60, retirement_age=64)
    data["meta"]["end_year"] = 2028
    first = data["people"][0]
    pension = {"kind": "pension", "id": "plan", "company": "Example Co", "benefit_annual": 20000, "start_age": 65}
    pension |= {"vesting_years": 0, "lump_sum_option": True}
    pension |= {} if survivor_pct is None else {"survivor_pct": survivor_pct}
    pension |= {} if stated is None else {"lump_sum_amount": stated}
    people = []
    for name, accounts in (("alex", [pension]), ("sam", [])):
        bank = {"kind": "bank", "id": f"{name}_bank", "company": "B", "balance": 0, "interest_pct": 0}
        person = {**first, "id": name, "name": name.title(), "jobs": [], "accounts": [bank, *accounts]}
        people.append(person | {"spending": {"amount_annual": 0, "growth_pct": 0}})
    data |= {
        "people": people,
        "relationships": {"marriages": [{"spouses": ["alex", "sam"]}]},
        "events": [{"action": "die", "person": "alex", "at": "2026-06"}],
    }
    return data


def _paid(built) -> float:
    built.model.checks = "strict"
    built.model.run()
    return sum(entry.amount for entry in built.model.ledger.entries if "ension" in str(entry.source))


class TestTheSurvivorsShareOfAStatedLumpSum(unittest.TestCase):
    def test_it_is_that_share(self):
        for share, paid in ((None, 0), (1, 2000), (50, 100000), (100, 200000)):
            with self.subTest(survivor_pct=share):
                self.assertAlmostEqual(_paid(_built(_widow(share))), paid, places=2)

    def test_as_of_one_that_is_figured(self):
        whole = _paid(_built(_widow(100, stated=None)))
        self.assertGreater(whole, 100000)
        self.assertAlmostEqual(_paid(_built(_widow(50, stated=None))), whole / 2, places=2)

    def test_a_household_saved_after_the_death_pays_the_same(self):
        built = _built(_widow(50))
        for _ in range(6):  # (the death in June, the payment in July)
            built.model.step()
        saved = spec_from_model(built.model).model_dump(mode="json", by_alias=True, exclude_none=True)
        self.assertAlmostEqual(_paid(_built(saved)), 100000, places=2)


if __name__ == "__main__":
    unittest.main()
