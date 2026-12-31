# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A household pays, and is asked about its payments to, only the tax systems of the countries its model involves: a country
that is registered and nothing more has no say in it."""

import unittest
from unittest import mock

from ..account.bank import BankAccount
from ..countries import get_country
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from .stub_countries import register_stub_countries


class TestSystemsAskedForPayments(unittest.TestCase):
    def test_a_country_the_model_does_not_involve_is_not_asked(self):
        register_stub_countries(self)
        asked = []
        for code in ("CA", "ZZ", "ZY"):
            system = get_country(code).tax_system
            for name in ("pays_instalments", "instalments", "balance_labels"):
                noted = mock.patch.object(
                    type(system),
                    name,
                    side_effect=lambda *a, code=code, name=name: asked.append((code, name)) or ("", ""),
                )
                noted.start()
                self.addCleanup(noted.stop)
        model = LifeModel(start_year=2026, end_year=2027, seed=1)
        family = Family(model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 71}
        for name, details in (("Pat", dies), ("Robin", {})):
            person = Person(family, name, 70, 60, Spending(model, base_annual=1000), **details)
            BankAccount(person, balance=50000)
        model.run()
        self.assertEqual(list(model.countries), ["US"])
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
