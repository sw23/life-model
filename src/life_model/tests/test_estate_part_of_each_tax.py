# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""How each tax settled with a joint return is divided between a decedent and the surviving spouse.

Treas. Reg. §20.2053-6(f) divides the joint tax by "the amount of income tax for which the decedent would have been liable if he
had filed a separate return". Self-employment tax is on the return but is each worker's own (IRC §1401 taxes "the
self-employment income of every individual"), and state income tax is divided by what each would owe the state.
"""

import unittest

from ..countries import get_country
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .test_estate_owes_its_part_of_a_joint_return import Household


class TestEachTaxByItsOwnRule(Household):
    """The fixture's rates: 10% of the first 40,000 (80,000 joint) and 25% above it, a standard deduction of 10,000 (20,000),
    or itemized the state tax up to 40,000; a flat state tax of 5% after the standard deduction; Additional Medicare Tax of 0.9%
    above 125,000 (250,000)."""

    def business(self, person, profit: float) -> None:
        Job(person, company="Example Shop", pay=BusinessProfit(), salary=Salary(self.model, base_annual=profit))

    def test_self_employment_tax_is_the_workers_own(self):
        """By the death in July Pat has pay of 350,000 and Sam a profit of 87,500.

        Sam's self-employment tax: 87,500 x 92.35% = 80,806.25, at 15.3% = 12,363.36; none of it is Pat's.
        Separate returns: Pat 77,250 (10% of 40,000 and 25% of 293,000, after the itemized 17,000) + 2,025 (0.9% of 225,000) =
        79,275, and 17,000 to the state; Sam 4,000 + 25% of 37,500 = 13,375, and 5% of 77,500 = 3,875.
        The joint return: the state's 5% of 417,500 = 20,875 is more than the standard deduction, so 416,625 is taxed: 8,000 + 25%
        of 336,625 = 92,156.25, and 0.9% of 350,000 + 80,806.25 - 250,000 = 1,627.26: 93,783.51.
        Pat's part: 93,783.51 x 79,275 / 92,650 = 80,244.92, and all of the 20,875 x 17,000 / 20,875 = 17,000. Withheld: 0.9% above
        200,000, 1,350."""
        self.household()
        self.job(self.pat, 600000, 0)
        self.business(self.sam, 150000)
        owed = 93783.50625 * 79275 / 92650 + 17000 - 1350
        self.assertAlmostEqual(self.deducted(), owed, delta=0.05)

    def test_ones_own_self_employment_tax_is_all_owed(self):
        """The same couple the other way: Pat, who has the profit, owes all of the 12,363.36 and the rest of the others."""
        self.household()
        self.job(self.sam, 600000, 0)
        self.business(self.pat, 150000)
        owed = 87500 * 0.9235 * 0.153 + 93783.50625 * 13375 / 92650 + 3875
        self.assertAlmostEqual(self.deducted(), owed, delta=0.05)

    def test_last_years_return(self):
        """In January, with the return of the year before still to be settled: Pat had pay of 600,000 with 20% withheld, and Sam
        a profit of 150,000.

        Sam's self-employment tax: 12.4% of 110,000 and 2.9% of 138,525 = 17,657.23, half of it deducted: 141,171.39 of income.
        Separate returns: Pat 4,000 + 25% of 540,000 (20,000 of state tax itemized) + 0.9% of 475,000 = 143,275, and 5% of 590,000
        = 29,500 to the state; Sam 4,000 + 25% of 91,171.39 + 0.9% of 13,525 = 26,914.57, and 6,558.57.
        The joint return: 36,058.57 to the state, 8,000 + 25% of 625,112.82 = 164,278.20, and 0.9% of 488,525 = 4,396.73:
        168,674.93. Pat's part is 168,674.93 x 143,275 / 170,189.57 + 29,500, less the 120,000 and 3,600 withheld. The rest of the
        balance is Sam's."""
        self.household(died="2027-06", years=2)
        self.job(self.pat, 600000, 20)
        self.business(self.sam, 150000)
        for _ in range(13):
            self.model.step()
        system = get_country("US").tax_system
        result = self.pat._joint_return_of_last_year(system, self.sam)
        pats, sams = (
            system.part_of_joint_balance(one, other, result, result.balance_due)
            for one, other in ((self.pat, self.sam), (self.sam, self.pat))
        )
        self.assertAlmostEqual(pats, 168674.93 * 143275 / 170189.57 + 29500 - 123600, delta=0.05)
        self.assertAlmostEqual(pats + sams, result.balance_due, places=2)


if __name__ == "__main__":
    unittest.main()
