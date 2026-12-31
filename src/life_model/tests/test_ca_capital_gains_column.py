# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The model frame's ``Capital Gains`` for a household in Canada: the whole of the net gains realized in the year, of which
line 12700 has half."""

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


def lines_12700(model, year: int) -> list[float]:
    """Line 12700 of everybody's Canadian return for ``year``."""
    returns = [person.profile("CA").returns.get(year) for person in model.household.people.values()]
    return [one.detail.lines.get("T1:12700", 0.0) for one in returns if one is not None]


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


class TestTheYearOfADeath(unittest.TestCase):
    """The last return's gains are on the heir who settles it, as the household's."""

    @staticmethod
    def dies(others: str | None, *, spent: float = 0) -> dict:
        """Pat dies in June 2026 with the fund of 100,000 that cost 40,000, after spending ``spent`` in April."""
        spec = household()
        pat = spec["people"][0]
        spec["events"][0] |= {"amount": spent, "at": {"year": 2026, "month": 4}}
        if not spent:
            spec["events"] = []
            pat["accounts"][0]["balance"] = 100000
        spec["events"].append({"action": "die", "person": "pat", "at": {"year": 2026, "month": 6}})
        if others is not None:
            bank = {"kind": "bank", "id": "robin_bank", "company": "Credit Union", "balance": 100000}
            spec["people"].append({**pat, "id": "robin", "name": "Robin", "accounts": [{**bank, "interest_pct": 0}]})
        if others == "spouse":
            spec["people"][1]["accounts"][0]["balance"] = 0
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        spec["meta"]["accepted_warnings"] += ["unmarried_adults"]
        return spec

    def test_the_deemed_disposition(self):
        """60,000, whoever is left."""
        for others in (None, "heir"):
            with self.subTest(others):
                _, result = ran(self.dies(others))
                self.assertAlmostEqual(column(result)[2026], 60000, places=6)

    def test_a_sale_before_the_death_beside_the_survivors_own(self):
        model, result = ran(self.dies("spouse", spent=40000))
        lines = lines_12700(model, 2026)
        self.assertGreater(min(lines), 1000)
        self.assertAlmostEqual(column(result)[2026], 2 * sum(lines), places=6)


class TestAUSCitizen(unittest.TestCase):
    """Two returns have the same gains: the column is the residence's return's. The U.S. one has a foreign fund's as
    ordinary income (IRC 1296)."""

    @staticmethod
    def citizen(spec: dict) -> dict:
        for person in spec["people"]:
            person["citizenship"] = ["CA", "US"]
        spec["economy"]["currencies"] = {"USD": {"inflation_pct": 0}}
        spec["economy"]["fx"] = {"pairs": {"USD/CAD": {"mode": "fixed", "rate": 1.4}}}
        spec["meta"]["accepted_warnings"] += ["fbar_fatca_reporting", "us_tax_without_credit", "pfic_simplified"]
        return spec

    def test_the_canadian_returns_gains(self):
        for joint in (False, True):
            with self.subTest(joint=joint):
                model, result = ran(self.citizen(household(joint=joint)))
                lines = lines_12700(model, 2026)
                self.assertGreater(sum(lines), 20000)
                self.assertAlmostEqual(column(result)[2026], 2 * sum(lines), places=6)

    def test_at_a_death(self):
        for others in (None, "heir"):
            with self.subTest(others):
                _, result = ran(self.citizen(TestTheYearOfADeath.dies(others)))
                self.assertAlmostEqual(column(result)[2026], 60000, places=6)


if __name__ == "__main__":
    unittest.main()
