# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An employer pension's country rules come from its country: the tax-free part of each payment that recovers the
employee's basis is the pension's country's tax system's (``TaxSystem.pension_exclusion``), and an account takes a
lump-sum rollover when its kind's rules accept one (``AccountRules.accepts_rollovers``)."""

import dataclasses
import unittest
from unittest import mock

from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..account.rules import AccountKind
from ..countries import get_country
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries
from .stub_countries.accounts import ZZ_RSP


def _person(model: LifeModel, age: int, **kwargs) -> Person:
    return Person(Family(model), "Pat", age, 60, Spending(model, base_annual=0), **kwargs)


class TestBasisRecovery(unittest.TestCase):
    def test_the_us_recovers_the_basis_by_the_simplified_method(self):
        model = LifeModel(start_year=2026, end_year=2026)
        pension = Pension(
            _person(model, 62), company="Co", vesting_years=0, benefit_annual=24_000, employee_basis=31_000
        )
        pension._commence()
        # Pub. 575 Table 1: 260 anticipated payments for a pensioner aged 61-65.
        self.assertEqual(pension.monthly_exclusion, 31_000 / 260)

    def test_a_zz_pension_recovers_the_basis_by_zz_s_rule(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026)
        person = _person(model, 62, country="ZZ")
        pension = Pension(person, company="Co", vesting_years=0, benefit_annual=24_000, employee_basis=31_000)
        self.assertEqual(pension.jurisdiction.country, "ZZ")
        pension._commence()
        self.assertEqual(pension.monthly_exclusion, 0.0)  # the default: every payment taxable
        system = get_country("ZZ").tax_system
        with mock.patch.object(type(system), "pension_exclusion", lambda self, p: p.employee_basis / 100):
            pension._commence()
        self.assertEqual(pension.monthly_exclusion, 310.0)


class TestRollovers(unittest.TestCase):
    def test_a_kind_s_rules_say_whether_it_takes_a_rollover(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026)
        us = _person(model, 62)
        self.assertTrue(Pension._accepts_rollover(TraditionalIRA(us)))
        self.assertTrue(Pension._accepts_rollover(Job401kAccount(None, owner=us)))
        self.assertFalse(Pension._accepts_rollover(RothIRA(us)))
        zz = _person(model, 62, country="ZZ")
        self.assertFalse(Pension._accepts_rollover(RegisteredAccount(zz, ZZ_RSP)))
        rollover_kind = AccountKind(
            ZZ_RSP.code, "ZZ", dataclasses.replace(ZZ_RSP.rules, accepts_rollovers=True), name=ZZ_RSP.name
        )
        account = RegisteredAccount(zz, ZZ_RSP)
        account.kind = rollover_kind
        self.assertTrue(Pension._accepts_rollover(account))


if __name__ == "__main__":
    unittest.main()
