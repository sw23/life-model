# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What the marriage that a death ended still gives on the returns of a year in which the survivor married again.

* The CRA, line 32600 "for someone who died": "the deceased may have amounts that are not needed to reduce their federal tax to zero.
  If this is the case, you can transfer the remaining amounts to the return of the spouse or common-law partner". Schedule 2 takes
  one spouse's amounts, so a survivor who has a new spouse has the late spouse's or the new one's.
* The CRA, line 30300: "You supported your spouse or common-law partner at any time" in the year. CRA document 2003-0050255: the
  spouse who died and the new one can each claim it for the survivor, on the survivor's income of the whole year, and nobody can
  claim it for more than one person.

In 2026 the basic personal amount is 16,452, the age amount 9,208 and Ontario's 12,989 and 6,342.
"""

import unittest

from .test_ca_widowed_and_remarried import family, job, lines, pensioner, person


def unsplit(*people: str) -> dict:
    """Nobody splits a pension."""
    return {"tax_elections": [{"election": "pension_split", "person": who, "share_pct": "none"} for who in people]}


class TestTheSurvivorsReturn(unittest.TestCase):
    def test_the_late_spouses_unused_age_amount(self):
        """Robin, 76, had no income; Sam, 40, has none and no amounts to give."""
        found = lines(family(pensioner("pat", 60000), person("robin"), person("sam", "1986-01"), **unsplit("pat")))
        self.assertAlmostEqual(found["pat"]["T1:32600"], 9208, places=6)
        self.assertGreater(found["pat"]["ON428:58640"], 5000)
        self.assertAlmostEqual(found["pat"]["T1:30300"], 16452, places=6)  # for Sam, and only for Sam
        self.assertNotIn("T1:30300", found["robin"])

    def test_one_spouses_amounts_not_both(self):
        """Sam is 76 too, with 20,000 of pension: 2,000 + 9,208 less what 3,548 of taxable income over the basic amount needs."""
        found = lines(
            family(pensioner("pat", 60000), person("robin"), pensioner("sam", 20000), **unsplit("pat", "sam"))
        )
        self.assertAlmostEqual(found["pat"]["T1:32600"], 9208, places=6)

    def test_the_late_spouse_is_claimed_when_nobody_else_is(self):
        """Sam, with 90,000, has the higher income, and claims nothing for Pat, who has 40,000. Pat supported Robin, who had none."""
        pat, sam = (person(key, "1986-01", **job(key, pay)) for key, pay in (("pat", 40000), ("sam", 90000)))
        found = lines(family(pat, person("robin", "1986-01"), sam))
        self.assertAlmostEqual(found["pat"]["T1:30300"], 16452, places=6)
        self.assertNotIn("T1:30300", found["sam"])


class TestTheLastReturn(unittest.TestCase):
    def test_both_claim_the_survivor(self):
        """Robin, 90,000 to November, and Sam, 60,000, each on Pat's 5,000."""
        pat, robin, sam = (
            person(key, "1986-01", **job(key, pay)) for key, pay in (("pat", 5000), ("robin", 90000), ("sam", 60000))
        )
        found = lines(family(pat, robin, sam, died=11, married=12))
        claim = 16452 - found["pat"]["T1:23600"]
        self.assertAlmostEqual(found["robin"]["T1:30300"], claim, places=6)
        self.assertAlmostEqual(found["sam"]["T1:30300"], claim, places=6)

    def test_the_survivors_unused_amounts_are_given_once(self):
        """Pat's age amount goes to Sam."""
        people = person("pat"), pensioner("robin", 90000), pensioner("sam", 60000)
        found = lines(family(*people, **unsplit("robin", "sam")))
        self.assertAlmostEqual(found["sam"]["T1:32600"], 9208, places=6)
        self.assertNotIn("T1:32600", found["robin"])


if __name__ == "__main__":
    unittest.main()
