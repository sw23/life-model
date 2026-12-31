# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The conservation check allows for the rounding of floating-point amounts, which grows with them, and for no more."""

import unittest

from ..checks import CONSERVATION_TOLERANCE, ConservationRecord, assert_conservation
from ..invariants import check_model
from ..spec import build_model
from .spec_helpers import fixture_config, minimal, spec_of

TRILLION = 1e12


def _record(size: float, residual: float) -> ConservationRecord:
    return ConservationRecord(
        year=2030, opening_net_worth=-size, closing_net_worth=-size + residual, inflows=0.0, outflows=0.0
    )


class TestTheTolerance(unittest.TestCase):
    def test_a_household_of_any_ordinary_size_is_held_to_a_dollar(self):
        for size in (0.0, 1e5, 1e9, TRILLION, 9 * TRILLION):
            with self.subTest(size=size):
                self.assertTrue(_record(size, 0.99).ok())
                self.assertFalse(_record(size, 1.01).ok())

    def test_a_larger_one_to_the_rounding_of_its_amounts(self):
        self.assertTrue(_record(2888 * TRILLION, 2.5).ok())
        self.assertFalse(_record(2888 * TRILLION, 1000).ok())

    def test_the_flows_count_too(self):
        flows = ConservationRecord(2030, 0.0, 2.5, inflows=2888 * TRILLION, outflows=2888 * TRILLION)
        self.assertTrue(flows.ok())

    def test_a_tolerance_of_the_callers_own_is_a_floor_as_well(self):
        self.assertFalse(_record(1e6, 0.02).ok(0.01))
        self.assertTrue(_record(1e6, 5).ok(10))


class TestAHouseholdRuinedForGenerations(unittest.TestCase):
    """Unpaid bills at a credit card's rate for 135 years: about 3,500 trillion of debt."""

    @classmethod
    def setUpClass(cls):
        spec = minimal(age=20, birth="1980-01")
        spec["meta"].update(start_year=2000, end_year=2200)
        spec["people"][0]["accounts"] = [{"kind": "bank", "balance": 1000}]
        spec["people"][0]["jobs"][0]["salary_annual"] = 90000
        cls.result = build_model(spec_of(spec), config=fixture_config(), seed=1).run()

    def test_its_rounding_is_past_a_dollar(self):
        worst = max(abs(record.residual) for record in self.result.conservation())
        self.assertGreater(worst, CONSERVATION_TOLERANCE)

    def test_no_check_takes_it_for_lost_money(self):
        self.assertEqual([record.year for record in self.result.conservation() if not record.ok()], [])
        model = self.result._model
        assert_conservation(model)
        assert_conservation(model, monthly=True)
        rules = ("conservation", "monthly_conservation", "continuity")
        self.assertEqual([str(v) for v in check_model(model) if v.invariant in rules], [])


if __name__ == "__main__":
    unittest.main()
