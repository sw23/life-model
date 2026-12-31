# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple's Ontario credits in the year one of them dies, worked by hand.

* **LIFT** (line 62140). Schedule ON428-A (5006-A): "If your spouse or common-law partner died at any time during the year,
  complete Part A as if you were single." The 2025 Ontario information guide (5006-PC, line 85) has the same for the return of
  the person who died: "complete Part A to calculate the credit as if the deceased was single."
* **The tax reduction for children** (Form ON428, line 75). The rule that only the higher net income claims it is for somebody
  with a spouse on December 31, and "if your spouse or common-law partner died at any time during the year, you are not
  considered to have a spouse or common-law partner at the end of the year" (5006-PC). Either return may then claim, but "only
  one person can claim the reduction for a dependent child".
* **CARE** (line 63050). Schedule ON479-A (5006-TCA) counts a supporting person's income only if they "lived with you at any time
  in 2025 and at any time in the first 60 days of 2026", which nobody who died in the year did.
"""

import unittest
from dataclasses import replace

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.couple import couple_terms
from ..countries.ca.t1 import T1Facts
from .test_ca_payroll import employee

LAW = CAConfigModel.load_defaults().for_year(2026).this_year
FREE = {"cost_override_annual": 0, "college_cost_annual": 0}


def child(key: str, born: int, care: float = 0.0) -> dict:
    return {
        "id": key,
        "name": key.capitalize(),
        "birth_year": born,
        "birth_month": 5,
        "care_expenses_annual": care,
        **FREE,
    }


def couple(pats: float, robins: float, *children: dict, month: int | None = 11) -> dict:
    """Pat, paid ``pats`` a year, who dies in ``month``, and Robin, paid ``robins``, with the children."""
    spec = employee(jobs=[{"id": "pats", "company": "Example Analytics", "salary_annual": pats}])
    (pat,) = spec["people"]
    robin = {
        **pat,
        "id": "robin",
        "name": "Robin",
        "accounts": [{**pat["accounts"][0], "id": "savings", "company": "Credit Union"}],
        "jobs": [{"id": "robins", "company": "Example Consulting LLC", "salary_annual": robins}],
        "children": list(children),
    }
    spec["people"].append(robin)
    spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    if month is not None:
        spec["events"] = [{"action": "die", "person": "pat", "at": {"year": 2026, "month": month}}]
    spec["meta"]["accepted_warnings"] += ["earlier_returns_not_given"]
    return spec


def lines(spec: dict) -> dict:
    """Each one's lines of 2026."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    model.run()
    return {key: person.profile("CA").returns[2026].detail.lines for key, person in people.items()}


class TestTheSurvivor(unittest.TestCase):
    def test_the_low_income_credit_is_on_their_own_income(self):
        # Robin's 30,000: net income 30,000 - 265 = 29,735, under 32,500, so the credit is all of 875 (5.05% of 30,000 is more).
        # The tax before it is 5.05% x (29,735 - 12,989 - 1,311.75 - 489) = 754.74, which it covers. The premium stays.
        robin = lines(couple(120000, 30000, month=12))["robin"]
        self.assertAlmostEqual(robin["ON428:62140"], 754.74, places=2)
        self.assertAlmostEqual(robin["T1:42800"], 300.00, places=2)

    def test_care_and_the_children(self):
        # Robin's 45,000 less 415 of enhanced CPP and 8,000 of child care: 36,585. Ontario tax 5.05% x (36,585 - 12,989 - 11,029
        # - 2,787.75 for CPP and EI) = 493.85. The reduction is 2 x (300 + 2 x 554) - 493.85, so all of it. The premium:
        # 300 + 6% x 585 = 335.10. CARE at 36,585 + 8,000 = 44,585 is 57%.
        robin = lines(couple(120000, 45000, child("kit", 2021, 8000), child("lee", 2018)))["robin"]
        self.assertAlmostEqual(robin["T1:21400"], 8000, places=6)
        self.assertAlmostEqual(robin["ON428:tax_reduction"], 493.85, places=2)
        self.assertAlmostEqual(robin["T1:42800"], 335.10, places=2)
        self.assertAlmostEqual(robin["ON479:63050"], 4560.00, places=2)

    def test_the_next_year_and_a_living_couple(self):
        # With a spouse all year who is paid 120,000: no LIFT, and CARE at 36,585 + 8,000 + 118,873 is nothing.
        robin = lines(couple(120000, 45000, child("kit", 2021, 8000), child("lee", 2018), month=None))["robin"]
        self.assertNotIn("ON428:62140", robin)
        self.assertNotIn("ON479:63050", robin)


class TestTheOneWhoDied(unittest.TestCase):
    def test_the_low_income_credit_is_on_their_own_income(self):
        # 2,500 a month to November is 27,500 of pay. Robin's 120,000 does not count.
        found = lines(couple(30000, 120000))
        self.assertGreater(found["pat"]["ON428:62140"], 0)
        self.assertNotIn("ON428:tax_reduction", found["robin"])

    def test_care_is_on_their_own_income(self):
        # Pat has the lower net income and deducts the care. CARE is at Pat's own adjusted income: 41,250 paid to November less
        # 380.42 of enhanced CPP, so 57%.
        pat = lines(couple(45000, 120000, child("kit", 2021, 8000)))["pat"]
        self.assertAlmostEqual(pat["T1:21400"], 8000, places=6)
        self.assertAlmostEqual(pat["ON479:63050"], 4560.00, places=2)


class TestWhoClaimsTheChildren(unittest.TestCase):
    def claimed(self, pats: float, robins: float, *, died: bool = True) -> tuple[bool, bool]:
        """Who claims two children, for the pay of each: Pat, who died, and Robin."""
        family = {"dependants": 2, "eligible_dependant_income": 0.0}
        pat = T1Facts(age=40, employment=pats, final=died, **family)
        robin = replace(pat, employment=robins, final=False, widowed=died)
        terms = couple_terms((pat, robin), 0, 0.0, LAW).terms
        return terms[0].claims_dependants, terms[1].claims_dependants

    def test_only_one_of_the_two(self):
        # Pat's tax at 120,000 is too high for a reduction. The survivor's is not, whoever had more income.
        self.assertEqual(self.claimed(120000, 38000), (False, True))
        # Neither has tax to reduce: the survivor claims.
        self.assertEqual(self.claimed(0, 0), (False, True))

    def test_the_final_return_when_it_reduces_that_tax_more(self):
        # Pat's tax at 38,000 is 1,263.06, less 600 of LIFT: 663.06 is left, and nothing with the children (twice 1,408 less
        # 1,263.06 is more than it). Robin has no income, or has claimed the eligible dependant and has 106.10 left.
        self.assertEqual(self.claimed(38000, 0), (True, False))
        self.assertEqual(self.claimed(38000, 38000), (True, False))

    def test_a_living_couple_by_net_income(self):
        self.assertEqual(self.claimed(38000, 30000, died=False), (True, False))
        self.assertEqual(self.claimed(30000, 38000, died=False), (False, True))


if __name__ == "__main__":
    unittest.main()
