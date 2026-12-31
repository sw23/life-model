# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. return of the year in which one of two spouses dies, when one of them is a non-resident alien.

* IRC §6013(a)(1): "no joint return shall be made if either the husband or wife at any time during the taxable year is a nonresident alien".
  The death changes nothing of it: they are married for the year (§7703(a)(1)), so each has a separate return.
* §6013(g)(1), (4)(B): somebody treated as a resident by election is so "for all of such taxable year", and the election ends with the first
  taxable year of the survivor "following the taxable year in which such death occurred".
* §2(b)(2)(B): the spouse of a non-resident alien counts as unmarried for head of household status.
* §2(a)(2)(B): somebody is a surviving spouse only if "a joint return could have been made" for the year of the death.

The fund of ``test_us_foreign_fund_lots``: CAD 800,000 that cost 100,000, at 1.40 a U.S. dollar in 2026 and 1.25 in 2027.
"""

import unittest
from unittest import mock

import yaml

from ..api import build
from ..countries.us.joint_return import part_of_joint_balance
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax_system import US_TAX_SYSTEM
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN
from .test_us_foreign_fund_lots import moving

JOINT, SEPARATE = FilingStatus.MARRIED_FILING_JOINTLY, FilingStatus.MARRIED_FILING_SEPARATELY
HEAD, SINGLE = FilingStatus.HEAD_OF_HOUSEHOLD, FilingStatus.SINGLE


class TestTheYearOfADeath(unittest.TestCase):
    def returns(self, spec: dict) -> dict:
        """The U.S. returns by person and year."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        result = model.run()
        ids = {person.unique_id: key for key, person in model.household.people.items()}
        return {(ids[one.unit_id], one.year): one for one in result.tax_returns.values()}

    def test_the_survivor_of_a_nonresident_alien(self):
        """Robin, the citizen, had 250,000 of their half in 2026. In 2027 their half rises by 34,285.71 and Pat's, from its cost of 35,714.29 to
        320,000, by 284,285.71. On a separate return the threshold is 125,000 (§1411(b)(2)): 3.8% of 193,571.43."""
        found = self.returns(moving(fund(800000, 100000, joint=True), late=CANADIAN))
        robin, pat = found["robin", 2027], found["pat", 2027]
        self.assertEqual([FilingStatus[one.filing_status] for one in (robin, pat)], [SEPARATE, SEPARATE])
        self.assertAlmostEqual(robin.total_income, 318571.43, places=2)
        self.assertAlmostEqual(robin.niit, 7355.71, places=2)
        self.assertEqual(pat.total_income, 0)

    def test_the_survivor_who_is_the_nonresident_alien(self):
        """Pat, a citizen, sells nothing before dying in 2027, and Robin has no U.S. income."""
        found = self.returns(moving(fund(800000, 100000), other=CANADIAN))
        for who in ("pat", "robin"):
            self.assertEqual(FilingStatus[found[who, 2027].filing_status], SEPARATE)
            self.assertEqual(found[who, 2027].total_income, 0)

    def test_two_citizens(self):
        """One joint return, with the joint threshold: 3.8% of (68,571.43 - 250,000) is nothing."""
        found = self.returns(moving(fund(800000, 100000, joint=True)))
        self.assertEqual([who for who, year in found if year == 2027], ["robin"])
        self.assertEqual(FilingStatus[found["robin", 2027].filing_status], JOINT)
        self.assertAlmostEqual(found["robin", 2027].total_income, 68571.43, places=2)

    def test_an_election_in_force(self):
        """Whoever of the two dies, the election holds for the year of the death: one joint return, with the rise of both halves. In 2028
        each half falls by 70,000, of which Robin takes back all of their own and the 34,285.71 since the death of the other. The
        year after, a survivor who is no U.S. person is a non-resident alien again."""
        for late, other in ((CANADIAN, BOTH), (BOTH, CANADIAN)):
            with self.subTest(late=late):
                spec = moving(fund(800000, 100000, joint=True), late=late, other=other)
                spec["tax_elections"] = [
                    {"election": "nonresident_spouse_as_resident", "person": "robin", "from": 2020}
                ]
                found = self.returns(spec)
                self.assertEqual([who for who, year in found if year == 2027], ["robin"])
                self.assertEqual(FilingStatus[found["robin", 2027].filing_status], JOINT)
                self.assertAlmostEqual(found["robin", 2027].total_income, 68571.43, places=2)
                after = found.get(("robin", 2028))
                self.assertAlmostEqual(after.total_income if after else 0, -104285.71 if other == BOTH else 0, places=2)

    def test_a_survivor_with_a_child(self):
        """Head of household in the year of the death (§2(b)(2)(B)) and, as no joint return could have been made for it, the year after. The
        survivor of a citizen files jointly, then as a surviving spouse."""
        for late, statuses in ((CANADIAN, (HEAD, HEAD)), (BOTH, (JOINT, FilingStatus.QUALIFYING_SURVIVING_SPOUSE))):
            with self.subTest(late=late):
                spec = moving(fund(800000, 100000), late=late)
                spec["people"][1]["children"] = [{"name": "Kim", "birth_year": 2018, "cost_override_annual": 0}]
                spec["meta"]["accepted_warnings"].append("earlier_returns_not_given")
                found = self.returns(spec)
                self.assertEqual(
                    tuple(FilingStatus[found["robin", year].filing_status] for year in (2027, 2028)), statuses
                )


class TestWhatTheEstateOwes(unittest.TestCase):
    def test_no_joint_balance_to_divide(self):
        """Pat, a citizen, dies in June 2027. The estate of the spouse of a non-resident alien is not asked for a part of a joint return's
        balance (Treas. Reg. §20.2053-6(f)): there is no such return, for this year or the last one."""
        for other, divided in ((CANADIAN, False), (BOTH, True)):
            with self.subTest(other=other):
                model = build(yaml.safe_dump(moving(fund(800000, 100000), other=other)), seed=1, checks="strict")
                asked = []

                def spy(*args, asked=asked):
                    asked.append(args[0].name)
                    return part_of_joint_balance(*args)

                with mock.patch.object(
                    type(US_TAX_SYSTEM), "part_of_joint_balance", lambda _, *args, spy=spy: spy(*args)
                ):
                    model.run()
                self.assertEqual("Pat" in asked, divided)


if __name__ == "__main__":
    unittest.main()
