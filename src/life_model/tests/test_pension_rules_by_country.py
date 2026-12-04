# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An employer pension's tax rules come from each system taxing its owner: the tax-free part of each payment that
recovers the employee's basis is each system's own (``TaxSystem.pension_exclusion``), carried on the payment's income
entry, whatever the pension's country; and an account takes a lump-sum rollover when its kind's rules accept one
(``AccountRules.accepts_rollovers``)."""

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
from ..tax.income import IncomeType
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RSP
from .stub_countries.zy import ZY_PENSION_RECOVERY_PAYMENTS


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


class TestEachTaxingSystemsExclusion(unittest.TestCase):
    """24,000 a year with 60,000 of basis, from age 66 (the Simplified Method: 210 payments, 285.71 a month)."""

    SIMPLIFIED = 60_000 / 210

    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1, config=stub_fx_config())

    def _pension(self, situs: str, currency: str, **person) -> Pension:
        owner = Person(Family(self.model), "Ann", 66, 100, Spending(self.model, base_annual=0), **person)
        return Pension(
            owner,
            company="Acme",
            vesting_years=5,
            benefit_annual=24_000,
            start_age=66,
            employee_basis=60_000,
            jurisdiction=situs,
            currency=currency,
        )

    def _first_payment(self, pension: Pension):
        self.model.step()
        (entry,) = [e for e in pension.person.income.entries if e.income_type == IncomeType.PENSION]
        return entry

    def test_a_us_resident_s_foreign_pension_recovers_the_basis_by_the_simplified_method(self):
        pension = self._pension("ZZ", "ZZD", state="DEFAULT")
        entry = self._first_payment(pension)
        # The U.S. taxes its resident's ZZ pension net of its own exclusion; ZZ (non-resident) has none.
        self.assertEqual(pension.monthly_exclusions, {"US": self.SIMPLIFIED, "ZZ": 0.0})
        self.assertAlmostEqual(pension.monthly_exclusion, self.SIMPLIFIED)
        self.assertAlmostEqual(entry.amount, 2_000 - self.SIMPLIFIED)
        self.assertAlmostEqual(entry.taxable_for("ZZ"), 2_000)
        self.assertEqual((entry.gross, entry.currency), (2_000, "ZZD"))
        self.assertAlmostEqual(pension.remaining_bases["US"], 60_000 - self.SIMPLIFIED)
        self.assertEqual(pension.remaining_bases["ZZ"], 60_000)

    def test_a_foreign_resident_s_us_pension_is_taxed_on_the_gross_by_the_residence(self):
        pension = self._pension("US", "USD", country="ZZ")
        entry = self._first_payment(pension)
        self.assertAlmostEqual(entry.amount, 2_000 - self.SIMPLIFIED)  # the U.S. (non-resident) return
        self.assertAlmostEqual(entry.taxable_for("ZZ"), 2_000)

    def test_each_system_applies_its_own_exclusion(self):
        pension = self._pension("US", "USD", country="ZY")
        entry = self._first_payment(pension)
        zy = 60_000 / ZY_PENSION_RECOVERY_PAYMENTS
        self.assertEqual(pension.monthly_exclusions, {"US": self.SIMPLIFIED, "ZY": zy})
        self.assertAlmostEqual(entry.amount, 2_000 - self.SIMPLIFIED)
        self.assertAlmostEqual(entry.taxable_for("ZY"), 2_000 - zy)

    def test_the_single_names_set_the_first_taxing_system_s_figures(self):
        pension = self._pension("US", "USD", country="ZY")
        pension.remaining_basis = 30_000  # before payments start: the basis every system starts from
        self._first_payment(pension)
        zy = 60_000 / ZY_PENSION_RECOVERY_PAYMENTS
        self.assertAlmostEqual(pension.remaining_bases["ZY"], 30_000 - zy)
        pension.monthly_exclusion = 100.0
        pension.remaining_basis = 5_000.0
        self.assertEqual(pension.monthly_exclusions, {"US": 100.0, "ZY": zy})
        self.assertEqual(pension.remaining_bases["US"], 5_000.0)
        self.assertEqual((pension.monthly_exclusion, pension.remaining_basis), (100.0, 5_000.0))

    def test_a_payment_without_an_exclusion_is_booked_as_before(self):
        pension = self._pension("ZZ", "ZZD", country="ZZ")
        entry = self._first_payment(pension)
        self.assertEqual((entry.amount, entry.gross, entry.attributes), (2_000, 0.0, {"payment": "periodic"}))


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
