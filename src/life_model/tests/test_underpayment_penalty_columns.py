# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The estimated tax penalty (Form 2210) in the frame's tax columns: the ledger posts it with the year's tax, so every
column that adds up the year's tax counts it, and the return's own total tax does not."""

import unittest
from pathlib import Path

from .. import api
from ..tax_system import tax_result_from_dict, tax_result_to_dict
from .ontario_households import quiet_run

SPEC = Path(__file__).parent / "goldens" / "households" / "estimated_payments_penalty_2025" / "spec.yaml"


def _household() -> dict:
    data = api.load_spec(SPEC).model_dump(mode="json", exclude_none=True)
    data.pop("actuals", None)
    data["meta"]["end_year"] = 2026
    return data


class TestUnderpaymentPenaltyColumns(unittest.TestCase):
    def _check(self, data: dict) -> None:
        result = quiet_run(data, seed=1)
        frame, neutral = result.model_frame.set_index("Year"), result.neutral_frame.set_index("Year")
        rows = result.ledger[(result.ledger["year"] == 2025) & result.ledger["to_account"].isna()]
        (tax_return,) = result.tax_returns.for_year(2025)
        penalty = tax_return.estimated_tax_penalty
        self.assertGreater(penalty, 50)
        self.assertAlmostEqual(rows[rows["kind"] == "penalty"]["amount"].sum(), penalty, places=2)
        row = frame.loc[2025]
        self.assertAlmostEqual(row["Penalties"], penalty, places=2)
        self.assertAlmostEqual(row["Federal Taxes"], tax_return.federal_tax + penalty, places=2)
        self.assertAlmostEqual(row["Taxes"], rows[rows["kind"].isin(["tax", "penalty"])]["amount"].sum(), places=2)
        both = neutral.loc[2025, "Income Tax"] + neutral.loc[2025, "Payroll Contributions"]
        self.assertAlmostEqual(both, row["Taxes"], places=2)
        self.assertAlmostEqual(tax_return.total_tax, row["Taxes"] - penalty, places=2)

    def test_one_filer(self):
        self._check(_household())

    def test_a_couple(self):
        data = _household()
        data["people"].append(
            {
                "id": "alex",
                "name": "Alex",
                "age": 62,
                "retirement_age": 55,
                "spending": {"amount_annual": 0},
                "accounts": [
                    {"kind": "bank", "id": "alex_bank", "company": "Community Bank", "balance": 1000},
                    {
                        "kind": "pension",
                        "id": "alex_pension",
                        "company": "Example County",
                        "vesting_years": 0,
                        "benefit_annual": 40000,
                        "start_age": 55,
                    },
                ],
            }
        )
        data["relationships"] = {"marriages": [{"spouses": ["sam", "alex"]}]}
        self._check(data)

    def test_without_a_penalty_the_column_is_a_whole_zero(self):
        frame = quiet_run(api.example_spec("single_renter"), years=2, seed=1).model_frame
        self.assertEqual(frame[["Penalties"]].to_csv(index=False), "Penalties\n0\n0\n")

    def test_real_terms_and_a_saved_result(self):
        result = quiet_run(_household(), seed=1)
        found = result.tax_returns.results_for_year(2026)[0][2]
        real = result.real_terms().tax_returns.results_for_year(2026)[0][2]
        self.assertAlmostEqual(real.underpayment_penalty, found.underpayment_penalty / result.deflators[2026], places=6)
        self.assertEqual(
            tax_result_from_dict(tax_result_to_dict(found)).underpayment_penalty, found.underpayment_penalty
        )


if __name__ == "__main__":
    unittest.main()
