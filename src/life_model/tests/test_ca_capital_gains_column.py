# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame's ``Capital Gains`` for a household whose only return is Canadian: the whole of the net gains realized in
the year, of which line 12700 has half."""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee


def household(*, cost: float = 40000, joint: bool = False, **meta) -> dict:
    """Pat pays for 90,000 in June 2026 from a fund of 100,000."""
    fund = {"kind": "brokerage", "id": "fund", "company": "Example Brokerage", "growth_pct": 0, "dividend_yield_pct": 0}
    fund["lots"] = [{"value": 100000, "cost_basis": cost, "acquired_year": 2020}]
    spec = employee(jobs=[])
    spec["people"][0]["accounts"] += [{**fund, "joint": joint}]
    spec["meta"] |= {"end_year": 2027, **meta}
    spec["meta"]["accepted_warnings"] += ["fixed_growth"]
    spec["economy"] = {"inflation_pct": 0}
    if joint:
        bank = {"kind": "bank", "id": "robin_bank", "company": "Credit Union", "balance": 10000, "interest_pct": 0}
        spec["people"].append({**spec["people"][0], "id": "robin", "name": "Robin", "accounts": [bank]})
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [
        {"action": "one_time_expense", "person": "pat", "amount": 90000, "at": {"year": 2026, "month": 6}},
    ]
    return spec


def ran(spec: dict):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    return model, model.run()


def column(result) -> dict:
    frame = result.model_frame
    return dict(zip(frame["Year"], frame["Capital Gains"], strict=True))


class TestCapitalGains(unittest.TestCase):
    def test_the_whole_gain(self):
        for joint in (False, True):
            with self.subTest(joint=joint):
                model, result = ran(household(joint=joint))
                lines = [
                    result.tax_returns.result(("CA", 2026, person.unique_id)).detail.lines["T1:12700"]
                    for person in model.household.people.values()
                ]
                self.assertGreater(sum(lines), 20000)
                self.assertAlmostEqual(column(result)[2026], 2 * sum(lines), places=6)

    def test_a_loss(self):
        """A year of losses is a negative amount."""
        _, result = ran(household(cost=200000))
        self.assertLess(column(result)[2026], -70000)

    def test_a_year_without_a_sale(self):
        spec = household()
        spec["people"][0]["accounts"][0]["balance"] = 300000
        _, result = ran(spec)
        self.assertEqual(set(column(result).values()), {0})

    def test_in_the_reporting_currency(self):
        """At the year's average rate, as the U.S. return's gains are."""
        spec = household(reporting_currency="USD")
        spec["economy"]["currencies"] = {"CAD": {"inflation_pct": 0}}
        spec["economy"]["fx"] = {"pairs": {"USD/CAD": {"rate": 1.25}}}
        _, result = ran(spec)
        _, own = ran(household())
        self.assertAlmostEqual(column(result)[2026], column(own)[2026] / 1.25, places=6)


if __name__ == "__main__":
    unittest.main()
