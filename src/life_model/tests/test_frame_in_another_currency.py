# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame of a U.S. household that reports in another currency, against the same household in dollars: every
agent's money is converted, also that of an agent with no currency of its own (a child, a gift, health costs)."""

import unittest

from .. import api
from .ontario_households import quiet_run

RATE = 1.4


def _household() -> dict:
    data = api.example_spec("married_homeowners").model_dump(mode="json", exclude_none=True)
    data["meta"]["end_year"] = data["meta"]["start_year"]
    data["events"] = []
    person = data["people"][0]
    person["healthcare"] = {"medical_costs": True, "medicare": True}
    person["giving"] = [{"kind": "donation", "charity": "Example Charity", "amount_annual": 1000}]
    grant = {"grant_year": 2025, "value": 40000, "vesting_schedule_pct": [25, 25, 25, 25]}
    person["jobs"][0]["stock_plan"] = {"existing_grants": [grant], "growth_pct": 0}
    return data


class TestFrameInAnotherCurrency(unittest.TestCase):
    def test_every_money_column_is_converted(self):
        dollars = quiet_run(_household(), seed=1)
        data = _household()
        data["meta"]["reporting_currency"] = "CAD"
        data["economy"] = {
            "fx": {"pairs": {"USD/CAD": {"mode": "fixed", "rate": RATE}}},
            "currencies": {"USD": {"inflation_pct": 3}},
        }
        other = quiet_run(data, seed=1).model_frame.iloc[0]
        row = dollars.model_frame.iloc[0]
        for column in ("Debt", "Charity", "Dependent Costs", "Medical Costs", "Stock Vested"):
            self.assertGreater(row[column], 0, column)
        for column in dollars.money_columns:
            if "Net Worth" in column or "Brokerage" in column or "Home" in column:
                continue  # (their growth is by each currency's own economy)
            with self.subTest(column=column):
                self.assertAlmostEqual(other[column], row[column] * RATE, delta=0.02)


if __name__ == "__main__":
    unittest.main()
