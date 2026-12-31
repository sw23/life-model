# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The nondeductible basis in the IRAs of somebody who dies goes with the money: all their traditional IRAs are one contract (IRC
§408(d)(2)) with one Form 8606, and the basis remains with the IRA a beneficiary inherits (Pub. 590-B, "IRA with basis").

Worksheet: IRAs of 30,000 (with 2,000 of basis), 10,000 (with 8,000) and an empty one (with 2,000). The form has 12,000 of basis
in 40,000, 30%: 9,000 go with the 30,000 and 3,000 with the 10,000, whoever gets which. Of 1,000 the heir of either takes
out, 300 is not taxed."""

import itertools
import unittest

from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from .spec_helpers import fixture_config

IRAS = ((30000, 2000), (10000, 8000), (0, 2000))


class TestTheBasisOfTwoHeirs(unittest.TestCase):
    def _family(self, *names: str) -> dict:
        self.model = LifeModel(start_year=2026, end_year=2030, config=fixture_config())
        family = Family(self.model)
        return {n: Person(family, n, 40, 65, spending=Spending(self.model, base_annual=0)) for n in names}

    def _inherited(self, person: Person) -> list[tuple[float, float]]:
        accounts = self.model.registries.inherited_pretax_accounts.get_items(person)
        return [(round(account.balance, 2), round(account.basis, 2)) for account in accounts]

    def test_each_has_the_basis_of_their_part(self):
        """In whatever order the accounts were opened, and whoever the empty one names."""
        for order in itertools.permutations(IRAS):
            for empty_to in ("Robin", "Kim"):
                people = self._family("Alex", "Robin", "Kim")
                for balance, basis in order:
                    ira = TraditionalIRA(people["Alex"], balance=balance, nondeductible_basis=basis)
                    ira.beneficiary = people[{30000: "Robin", 10000: "Kim", 0: empty_to}[balance]]
                people["Alex"].die()
                with self.subTest(order=order, empty_to=empty_to):
                    self.assertEqual(self._inherited(people["Robin"]), [(30000, 9000)])
                    self.assertEqual(self._inherited(people["Kim"]), [(10000, 3000)])
                    for name in ("Robin", "Kim"):
                        heir = people[name]
                        self.model.registries.inherited_pretax_accounts.get_items(heir)[0].distribute(1000)
                        self.assertAlmostEqual(heir.income.totals_by_type()[IncomeType.PRETAX_DISTRIBUTION], 700)

    def test_a_spouse_and_another(self):
        """The spouse has 30,000 as their own IRA, with 9,000 of the basis; the empty one is left to them."""
        for order in itertools.permutations(IRAS):
            people = self._family("Alex", "Sam", "Kim")
            people["Alex"].get_married(people["Sam"])
            for balance, basis in order:
                ira = TraditionalIRA(people["Alex"], balance=balance, nondeductible_basis=basis)
                ira.beneficiary = people["Kim" if balance == 10000 else "Sam"]
            people["Alex"].die()
            with self.subTest(order=order):
                self.assertEqual(self._inherited(people["Kim"]), [(10000, 3000)])
                own = people["Sam"].traditional_iras
                self.assertEqual(sum(ira.balance for ira in own), 30000)
                self.assertAlmostEqual(sum(ira.nondeductible_basis for ira in own), 9000)

    def test_with_nothing_left_the_basis_stays(self):
        people = self._family("Alex", "Sam")
        people["Alex"].get_married(people["Sam"])
        for _ in range(2):
            TraditionalIRA(people["Alex"], balance=0, nondeductible_basis=500)
        people["Alex"].die()
        self.assertEqual(sum(ira.nondeductible_basis for ira in people["Sam"].traditional_iras), 1000)


if __name__ == "__main__":
    unittest.main()
