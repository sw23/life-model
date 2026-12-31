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
* **Child care** (line 21400). Form T778 (2025), page 2, "Other situations": the return of the person who died claims
  the expenses "paid while that person was living with the eligible child as if they were the only person supporting the
  child", and another person living with the child "may also be considered the only person supporting the child and can
  claim eligible child care expenses paid while living with the child, as long as the expenses were not claimed on the
  return of another person". The most for each child (Part B) and two thirds of earned income (Part D) are each return's
  own.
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
        # Pat deducts the care paid to November. CARE is at Pat's own adjusted income: 41,250 paid to November less
        # 380.42 of enhanced CPP, so 57%.
        pat = lines(couple(45000, 120000, child("kit", 2021, 8000)))["pat"]
        self.assertAlmostEqual(pat["T1:21400"], 8000 * 11 / 12, places=6)
        self.assertAlmostEqual(pat["ON479:63050"], 4180.00, places=2)


CARE = (child("kit", 2021, 8000), child("lee", 2023, 8000))


def paid(found: dict) -> float:
    """What the two returns come to: the tax, less the refundable credits (T1 lines 43500 and 47900)."""
    return sum(one["T1:43500"] - one.get("T1:47900", 0.0) for one in found.values())


class TestChildCare(unittest.TestCase):
    """Two children under 7, so at most 8,000 for each, and 16,000 of care in the year."""

    def care(self, found: dict) -> dict:
        return {key: (one.get("T1:21400", 0.0), one.get("ON479:63050", 0.0)) for key, one in found.items()}

    def check(self, found: dict, **expected):
        care = self.care(found)
        for who, (deduction, credit) in expected.items():
            with self.subTest(who=who):
                self.assertAlmostEqual(care[who][0], deduction, places=2)
                self.assertAlmostEqual(care[who][1], credit, places=2)

    def test_a_low_income_until_february(self):
        # Pat is paid 1,666.67, and two thirds of it is 1,111.11 of the 2,666.67 paid by then, at 75%. Robin has the
        # other 14,888.89. Robin's 120,000 less 1,127 of enhanced CPP: CARE at 118,873 is 17%.
        children = (child("kit", 2021, 8000), child("lee", 2018, 8000))
        found = lines(couple(10000, 120000, *children, month=2))
        self.check(found, pat=(1111.11, 833.33), robin=(13000, 2210.00))
        # Robin: 105,873 of net income. Federal 8,193.22 + 47,350 x 20.5% - 14% x (16,452 x 2 for the eligible dependant
        # + 1,501 + 4,642.52) = 12,433.32. Ontario 2,721.50 + 51,982 x 9.15% - 5.05% x (12,989 + 11,029 + 4,642.52) =
        # 6,030.49, 42.50 of surtax and 750 of premium. Less 2,210: 17,046.31. Pat has no tax: -833.33.
        self.assertAlmostEqual(paid(found), 16212.97, delta=0.011)

    def test_each_has_the_care_paid_in_their_time(self):
        # 8,000 by June and 8,000 after it, under 13,000 for the two children and two thirds of 22,500. Pat's 22,500
        # less 207.50 is 73%. Robin's 45,000 less 415 is 57%, and Robin has no tax but 335.10 of premium (as in
        # TestTheSurvivor).
        children = (child("kit", 2021, 8000), child("lee", 2018, 8000))
        found = lines(couple(45000, 45000, *children, month=6))
        self.check(found, pat=(8000, 5840.00), robin=(8000, 4560.00))
        self.assertAlmostEqual(paid(found), -10064.90, places=2)

    def test_the_survivor_claims_first_when_that_saves_more(self):
        # Pat's 200,000 gets nothing of CARE. Robin's 57% on all that the children allow is worth more than Pat's rate.
        children = (child("kit", 2021, 8000), child("lee", 2018, 8000))
        found = lines(couple(200000, 45000, *children, month=12))
        self.check(found, pat=(3000, 0), robin=(13000, 13000 * 0.57))

    def test_nothing_paid_after_the_death_is_on_the_last_return(self):
        # Robin has no earned income, so the 5,333.33 paid after August is nobody's.
        found = lines(couple(90000, 0.01, *CARE, month=8))
        self.check(found, pat=(16000 * 8 / 12, 16000 * 8 / 12 * 0.51))

    def test_a_living_couple(self):
        found = lines(couple(120000, 45000, *CARE, month=None))
        self.check(found, pat=(0, 0), robin=(16000, 0))

    def test_a_parent_without_a_spouse(self):
        # Pat has the half of the year to June, and Robin, who takes the children, what was paid after it.
        spec = couple(60000, 60000, month=6)
        del spec["relationships"]
        spec["people"][0]["children"] = [child("kit", 2021, 8000)]
        spec["meta"]["accepted_warnings"] += ["unmarried_adults"]
        found = lines(spec)
        self.assertAlmostEqual(found["pat"]["T1:21400"], 4000, places=6)
        self.assertAlmostEqual(found["robin"]["T1:21400"], 4000, places=6)

    def test_a_parent_nobody_inherits_from(self):
        spec = couple(60000, 0, month=6)
        spec["people"].pop()
        del spec["relationships"]
        spec["people"][0]["children"] = [child("kit", 2021, 8000)]
        self.assertAlmostEqual(lines(spec)["pat"]["T1:21400"], 4000, places=6)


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
