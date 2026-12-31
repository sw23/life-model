# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How much of a year's pension a couple can split in the year they marry.

Form T1032 (2025), line 18: the eligible pension income is multiplied by the "number of months married or living common-law"
over the 12 months of the year (or those up to the death, for a transferring spouse who died). The Income Tax Act, s.60.03(1),
"split-pension amount", counts each month "at any time during which the pensioner was married to" the other. Half of that is the
most that can be split.
"""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee

RRIF = {"kind": "rrif", "country": "CA", "id": "rrif", "balance": 900000, "growth_pct": 0}


def couple(*events: dict, married: bool = False, end: int = 2026) -> dict:
    """Pat, 80 all year, who has a RRIF, and Robin, 70, without income."""
    spec = employee(birth="1946-01", age=80, jobs=[], accounts=[])
    spec["tax_elections"] = [{"election": "pension_split", "person": "pat", "share": 50}]
    (pat,) = spec["people"]
    bank = {"kind": "bank", "company": "Community Bank", "balance": 100000, "interest_pct": 0}
    pat["accounts"] = [{**bank, "id": "bank"}, RRIF]
    robin = {**pat, "id": "robin", "name": "Robin", "birth": "1956-01", "age": 70}
    robin["accounts"] = [{**bank, "id": "savings"}]
    spec["people"].append(robin)
    spec["events"] = list(events)
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["fixed_growth", "unmarried_adults", "opening_room_not_given"]
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    return spec


def split(spec: dict, year: int = 2026) -> tuple[float, float]:
    """Pat's eligible pension income, and what of it moved to Robin."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    model.run()
    lines = [people[key].profile("CA").returns[year].detail.lines for key in ("pat", "robin")]
    pension, moved = lines[0]["T1:11500"], lines[0].get("T1:21000", 0.0)
    assert moved == lines[1].get("T1:11600", 0.0)
    return pension, moved


def marry(month: int) -> dict:
    return {"action": "marry", "person": "pat", "spouse": "robin", "at": {"year": 2026, "month": month}}


class TestTheMonthsMarried(unittest.TestCase):
    def test_a_marriage_in_november(self):
        # Two of twelve months: the most is 50% x 2/12 of the pension.
        pension, moved = split(couple(marry(11)))
        self.assertGreater(pension, 50000)
        self.assertAlmostEqual(moved, pension / 12, places=6)

    def test_the_year_after_it(self):
        pension, moved = split(couple(marry(11), end=2027), 2027)
        self.assertAlmostEqual(moved, pension / 2, places=6)

    def test_married_all_year(self):
        pension, moved = split(couple(married=True))
        self.assertAlmostEqual(moved, pension / 2, places=6)

    def test_a_marriage_and_the_death_of_the_pensioner(self):
        # Married in March, dies in June: four of the six months of Pat's year.
        die = {"action": "die", "person": "pat", "at": {"year": 2026, "month": 6}}
        pension, moved = split(couple(marry(3), die))
        self.assertAlmostEqual(moved, pension * 0.5 * 4 / 6, places=6)

    def test_a_marriage_and_the_death_of_the_other(self):
        # Four of twelve months.
        die = {"action": "die", "person": "robin", "at": {"year": 2026, "month": 6}}
        pension, moved = split(couple(marry(3), die))
        self.assertAlmostEqual(moved, pension * 0.5 * 4 / 12, places=6)


if __name__ == "__main__":
    unittest.main()
