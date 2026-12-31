# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The returns of somebody whose spouse died in the year and who married again in it, of the new spouse and of the one
who died.

At the end of the year they have a spouse, the new one, so their return is a couple's with that one:

* the spouse amount (CRA, line 30300) is on the new spouse's "net income for the full year if you got married" in the
  year;
* pension is split for the months of the new marriage (Form T1032, line 18), and "only one joint election can be made
  for a tax year";
* the unused age and pension amounts move between the two (line 32600: "you had a spouse or common-law partner at the
  end of the year").

The one who died had a spouse in the year too. Their last return can claim the unused amounts that spouse does not give the new
one (the CRA's line 32600 "for someone who died": the unused amounts go "to the deceased's final return"), the spouse amount
(CRA document 2003-0050255: beside the new spouse's), and the child care paid by the death (Form T778, page 2).
"""

import unittest

import yaml

from ..api import build
from .test_ca_payroll import employee
from .test_ca_year_of_a_death import child


def person(key: str, birth: str = "1950-01", *accounts: dict, **more) -> dict:
    (found,) = employee(birth=birth, age=2026 - int(birth[:4]), retirement_age=90)["people"]
    bank = {**found["accounts"][0], "id": f"{key}s_bank", "balance": 200000}
    return {**found, "id": key, "name": key.capitalize(), "accounts": [bank, *accounts], "jobs": [], **more}


def pensioner(key: str, amount: float) -> dict:
    plan = {"kind": "pension", "id": f"{key}s_pension", "company": "Example Pension", "benefit_annual": amount}
    return person(key, "1950-01", {**plan, "start_age": 65, "vesting_years": 0})


def job(key: str, salary: float) -> dict:
    return {"jobs": [{"id": f"{key}s_job", "company": f"Example {key.capitalize()} LLC", "salary_annual": salary}]}


def family(pat: dict, robin: dict, sam: dict, *, died: int = 3, married: int = 10, **more) -> dict:
    """Robin, Pat's spouse, dies in ``died``, and Pat marries Sam in ``married``."""
    spec = employee()
    spec["people"] = [pat, robin, sam]
    spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [
        {"action": "die", "person": "robin", "at": {"year": 2026, "month": died}},
        {"action": "marry", "person": "pat", "spouse": "sam", "at": {"year": 2026, "month": married}},
    ]
    spec["meta"]["accepted_warnings"] += ["unmarried_adults", "earlier_returns_not_given"]
    return {**spec, **more}


def lines(spec: dict) -> dict:
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    model.run()
    return {key: who.profile("CA").returns[2026].detail.lines for key, who in people.items()}


class TestTheNewCouple(unittest.TestCase):
    def test_the_pension_of_the_months_married(self):
        # Three of twelve months: half of 15,000. Sam's net income is then 7,500, and the spouse amount 16,452 - 7,500 =
        # 8,952 (Ontario's 12,132 - 7,500 = 4,632).
        split = {"tax_elections": [{"election": "pension_split", "person": "pat", "share_pct": 50}]}
        found = lines(family(pensioner("pat", 60000), person("robin"), person("sam"), **split))
        self.assertAlmostEqual(found["pat"]["T1:21000"], 7500, places=6)
        self.assertAlmostEqual(found["sam"]["T1:11600"], 7500, places=6)
        self.assertAlmostEqual(found["pat"]["T1:30300"], 8952, places=6)
        self.assertAlmostEqual(found["pat"]["ON428:58120"], 4632, places=6)
        self.assertNotIn("T1:11600", found["robin"])

    def test_the_unused_amounts_of_the_new_spouse(self):
        # Sam's 9,208 of age amount; Robin's is not claimed twice on Pat's return.
        found = lines(family(pensioner("pat", 60000), person("robin"), person("sam")))
        self.assertAlmostEqual(found["pat"]["T1:32600"], 9208, delta=2000.01)
        self.assertGreater(found["pat"]["T1:30300"], 0)

    def test_the_new_spouse_has_the_higher_income(self):
        found = lines(family(person("pat"), person("robin"), pensioner("sam", 60000)))
        self.assertIn("T1:30300", found["sam"])
        self.assertNotIn("T1:30300", found["pat"])


class TestTheLastReturn(unittest.TestCase):
    def test_it_has_the_care_paid_by_the_death(self):
        # Robin dies in June: 4,000 of the 8,000. The other 4,000 is for the lower income of Pat and Sam.
        pat = person("pat", "1986-01", children=[child("kit", 2021, 8000)], **job("pat", 45000))
        robin, sam = (person(key, "1986-01", **job(key, 90000)) for key in ("robin", "sam"))
        found = lines(family(pat, robin, sam, died=6))
        self.assertAlmostEqual(found["robin"]["T1:21400"], 4000, places=6)
        self.assertAlmostEqual(found["pat"]["T1:21400"], 4000, places=6)
        self.assertNotIn("T1:21400", found["sam"])

    def test_the_care_is_claimed_once_when_one_of_the_new_couple_dies_too(self):
        # Form T778, page 2: the expenses can be claimed "as long as the expenses were not claimed on the return of another
        # person". Robin's return has the 4,000 paid by March, and Pat's and Sam's the other 12,000 between them.
        children = [child("kit", 2021, 8000), child("lee", 2018, 8000)]
        pat = person("pat", "1986-01", children=children, **job("pat", 60000))
        robin, sam = (person(key, "1986-01", **job(key, pay)) for key, pay in (("robin", 45000), ("sam", 50000)))
        for died in ("pat", "sam"):
            with self.subTest(died=died):
                spec = family(pat, robin, sam, married=6)
                spec["events"].append({"action": "die", "person": died, "at": {"year": 2026, "month": 11}})
                claimed = {key: found.get("T1:21400", 0.0) for key, found in lines(spec).items()}
                self.assertAlmostEqual(claimed["robin"], 4000, places=6)
                self.assertAlmostEqual(claimed["pat"] + claimed["sam"], 12000, places=6)

    def test_the_spouse_amount(self):
        # Robin was paid 90,000 x 11/12 and supported Pat, who has 5,000 of income. Pat claims nobody and Sam, with
        # less, has nothing to claim: 16,452 - 5,000 on Robin's return.
        pat = person("pat", "1986-01", **job("pat", 5000))
        robin = person("robin", "1986-01", **job("robin", 90000))
        found = lines(family(pat, robin, person("sam", "1986-01"), died=11, married=12))
        self.assertAlmostEqual(found["robin"]["T1:30300"], 16452 - found["pat"]["T1:23600"], places=6)
        # Sam's income is the higher one here, and Sam's return claims Pat too.
        found = lines(family(pat, robin, person("sam", "1986-01", **job("sam", 60000)), died=11, married=12))
        self.assertIn("T1:30300", found["sam"])
        self.assertAlmostEqual(found["robin"]["T1:30300"], found["sam"]["T1:30300"], places=6)


class TestACoupleWhoInherit(unittest.TestCase):
    def test_their_returns_are_a_couples(self):
        # Robin and Sam are married, and Pat, who dies without a spouse, leaves them the last return to file.
        spec = family(person("pat", "1990-01"), pensioner("robin", 60000), person("sam"))
        spec["relationships"] = {"marriages": [{"spouses": ["robin", "sam"]}]}
        spec["events"] = [{"action": "die", "person": "pat", "at": {"year": 2026, "month": 3}}]
        found = lines(spec)
        self.assertGreater(found["robin"]["T1:21000"], 0)
        self.assertEqual(found["robin"]["T1:21000"], found["sam"]["T1:11600"])


if __name__ == "__main__":
    unittest.main()
