# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The basis in the IRAs of somebody who dies is divided among their own IRAs by value. An empty IRA that somebody other than a
spouse had left them is not one of these: what an heir inherits has a Form 8606 of its own (Pub. 590-B, "IRA with basis").

Worksheet: Alex leaves Kim an empty IRA with 5,000 of basis. Kim's own IRAs hold 30,000 (with 2,000 of basis) and 10,000 (with
2,000). Kim's form has 4,000 of basis in 40,000, 10%: 3,000 go with the 30,000 and 1,000 with the 10,000."""

import unittest

from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .spec_helpers import fixture_config


class TestAnEmptyIRAOfAnEarlierDeath(unittest.TestCase):
    def test_its_basis_is_not_divided_with_the_heirs_own(self):
        model = LifeModel(start_year=2026, end_year=2030, config=fixture_config())
        family = Family(model)
        alex, kim, robin = (
            Person(family, name, 40, 65, spending=Spending(model, base_annual=0)) for name in ("Alex", "Kim", "Robin")
        )
        alex.estate_beneficiary, kim.estate_beneficiary = kim, robin
        TraditionalIRA(alex, balance=0, nondeductible_basis=5_000)
        TraditionalIRA(kim, balance=30_000, nondeductible_basis=2_000)
        TraditionalIRA(kim, balance=10_000, nondeductible_basis=2_000)
        alex.die()
        self.assertEqual(len(kim.traditional_iras), 3)
        kim.die()
        inherited = model.registries.inherited_pretax_accounts.get_items(robin)
        self.assertEqual(
            sorted((round(account.balance, 2), round(account.basis, 2)) for account in inherited),
            [(10_000, 1_000), (30_000, 3_000)],
        )


if __name__ == "__main__":
    unittest.main()
