# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A packaged scenario with tax rates of its own has them for every filing status. A separate return and a qualifying surviving
spouse's go by the joint figures."""

import unittest
import warnings

from .. import api
from ..config.financial_config import default_financial_config
from ..config.scenarios import get_scenario, list_scenarios
from ..countries.us.tax.federal import FilingStatus
from .spec_helpers import minimal

STATUSES = {"single", "married_filing_jointly", "head_of_household"}


def _with_rates() -> dict:
    """The packaged scenarios that change a deduction or the brackets of any status."""
    federal = {name: get_scenario(name).get("tax", {}).get("federal", {}) for name in list_scenarios()}
    return {name: own for name, own in federal.items() if own.keys() & {"standard_deduction", "tax_brackets"}}


def _tax(scenario: str | None, child: bool) -> float:
    data = minimal()
    data["meta"] |= {"start_year": 2026, "end_year": 2026}
    data["people"][0]["jobs"] = [{"id": "job", "company": "Example Co", "salary_annual": 90000, "raise_pct": 0}]
    data["people"][0]["accounts"] = [{"kind": "bank", "balance": 0, "interest_pct": 0}]
    if child:
        data["people"][0]["children"] = [{"name": "Kid", "birth_year": 2015, "cost_override_annual": 0}]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return float(api.run(data, seed=1, scenario=scenario).model_frame["Federal Taxes"].iloc[0])


class TestScenariosOfEveryFilingStatus(unittest.TestCase):
    def test_a_scenario_changes_every_status_or_none(self):
        self.assertEqual(set(_with_rates()), {"high_tax", "low_tax", "tax_reform"})
        for name, federal in _with_rates().items():
            for table in ("standard_deduction", "tax_brackets"):
                with self.subTest(scenario=name, table=table):
                    self.assertEqual(set(federal.get(table, STATUSES)) & STATUSES, STATUSES)
            changed = default_financial_config().with_scenario(name).for_year(2026)
            published = default_financial_config().for_year(2026)
            for status in FilingStatus:
                with self.subTest(scenario=name, status=status):
                    for read in ("get_federal_standard_deduction", "get_federal_tax_brackets"):
                        self.assertNotEqual(getattr(changed, read)(status), getattr(published, read)(status))

    def test_a_head_of_households_figures_keep_the_published_ratio_to_the_single_ones(self):
        """As the joint ones do: the two lowest brackets are about 1.43 and 1.34 times as wide as a single person's, the
        others end where theirs do, and the deduction is half as much again. In round thousands."""
        published = default_financial_config().tax.federal.tax_brackets
        ratios = [
            ours[1] / single[1] for ours, single in zip(published.head_of_household, published.single, strict=True)
        ]
        for name, federal in _with_rates().items():
            with self.subTest(scenario=name):
                deduction, brackets = federal["standard_deduction"], federal["tax_brackets"]
                self.assertEqual(deduction["head_of_household"], 1.5 * deduction["single"])
                ours, single = brackets["head_of_household"], brackets["single"]
                self.assertEqual([row[2] for row in ours], [row[2] for row in single])
                self.assertEqual([row[0] for row in ours[1:]], [row[1] + 1 for row in ours[:-1]])
                for row, alone, ratio in zip(ours[:-1], single[:-1], ratios, strict=False):
                    self.assertAlmostEqual(row[1], alone[1] * ratio, delta=1000)

    def test_the_tax_of_a_parent(self):
        """Wages of 90,000 under ``high_tax``: a deduction of 15,000 leaves 75,000, taxed 14,000 x 15%, 40,000 x 25% and
        21,000 x 30%. ``low_tax``: 60,000, 29,000 x 5% and 31,000 x 10%. ``tax_reform``: 67,500, 17,000 x 10%, 43,000 x 12% and
        7,500 x 22%. Each is below the tax of somebody single."""
        for scenario, parent, single in (
            ("high_tax", 2100 + 10000 + 6300, 1500 + 7500 + 12000),
            ("low_tax", 1450 + 3100, 1000 + 4000 + 1500),
            ("tax_reform", 1700 + 5160 + 1650, 1200 + 3960 + 6600),
        ):
            with self.subTest(scenario=scenario):
                self.assertLess(parent, single)
                self.assertAlmostEqual(_tax(scenario, child=True), parent, delta=1)
                self.assertAlmostEqual(_tax(scenario, child=False), single, delta=1)


if __name__ == "__main__":
    unittest.main()
