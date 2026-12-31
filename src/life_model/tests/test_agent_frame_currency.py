# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The agent frame's ``Currency``: what the money of each row is in, in the year of the row."""

import tempfile
import unittest

from .. import api
from ..results import RunResult
from .ontario_households import quiet_run
from .stub_countries import register_stub_countries
from .test_costs_across_a_move import _household


class TestAgentFrameCurrency(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def _currencies(self, frame) -> dict[tuple[str, int], str]:
        return {(row.Type, row.Year): row.Currency for row in frame.itertuples()}

    def test_each_row_names_its_currency(self):
        """Alex reports in ZZD and moves from Texas to ZZ in July 2027, which restates the budget in ZZD. The bank keeps its
        dollars; what a person, a child, a dependent, a family and health costs report is in ZZD throughout."""
        frame = quiet_run(_household("ZZD"), seed=1).agent_frame
        self.assertFalse(frame["Currency"].isna().any())
        found = self._currencies(frame)
        for year in (2026, 2027, 2028):
            for kind in ("Person", "Family", "Child", "Dependent", "MedicalCosts", "PublicHealthCoverage"):
                if (kind, year) in found:
                    self.assertEqual(found[kind, year], "ZZD", (kind, year))
            self.assertEqual(found["BankAccount", year], "USD")
        self.assertEqual([found["Spending", year] for year in (2026, 2027, 2028)], ["USD", "ZZD", "ZZD"])
        self.assertIn(("Child", 2028), found)

    def test_converted_rows_add_up_to_the_model_frame(self):
        """With the rates of the years (4 a dollar, 5 in 2028), each column of flows is the sum of its rows."""
        result = quiet_run(_household("ZZD"), seed=1)
        frame, rate = result.agent_frame, {2026: 4, 2027: 4, 2028: 5}
        factor = [rate[row.Year] if row.Currency == "USD" else 1 for row in frame.itertuples()]
        for column in ("Dependent Costs", "Medical Costs", "Spending", "Taxes", "Bank Balance"):
            rows = (frame[column].astype(float) * factor).groupby(frame["Year"]).sum()
            for year, total in result.model_frame.set_index("Year")[column].items():
                with self.subTest(column=column, year=year):
                    self.assertAlmostEqual(rows[year], total, delta=0.02)

    def test_agents_that_left_keep_their_rows(self):
        household = _household("ZZD")
        household["people"].append(
            {
                "id": "blair",
                "name": "Blair",
                "age": 70,
                "retirement_age": 65,
                "residency": [{"country": "US", "state": "TX"}],
                "citizenship": ["US"],
                "spending": {"amount_annual": 10000, "growth_pct": 0},
                "accounts": [{"kind": "bank", "id": "b2", "company": "Example Bank", "balance": 50000}],
            }
        )
        household["events"].append({"action": "die", "person": "blair", "at": {"year": 2027, "month": 3}})
        frame = quiet_run(household, seed=1).agent_frame
        self.assertFalse(frame["Currency"].isna().any())
        self.assertEqual(set(frame[frame["Name"] == "Blair"]["Currency"]), {"ZZD"})

    def test_it_is_saved(self):
        result = quiet_run(_household("ZZD"), seed=1)
        with tempfile.TemporaryDirectory() as tmp:
            loaded = RunResult.load(result.to_csv(tmp))
        self.assertEqual(self._currencies(loaded.agent_frame), self._currencies(result.agent_frame))

    def test_one_currency_has_no_such_column(self):
        self.assertNotIn("Currency", quiet_run(api.example_spec("single_renter"), seed=1, years=2).agent_frame)


if __name__ == "__main__":
    unittest.main()
