# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tax withheld at payment in a currency other than the withholding system's, run with the stub countries under
strict checks with per-currency conservation.

Rates are fixed at 4 ZZD and 8 ZYD per USD (2 ZYD per ZZD), with no spread. ZZ's final non-resident tax is 15% of a
non-resident's ZZ-source pension, withheld when it is paid; what was withheld is credited on ZZ's return.

Worksheet
=========

**A ZZ pension paid in USD** (:class:`TestAPensionInAnotherCurrency`). Ann lives in ZY; a ZZ pension pays her 1,000
USD a month. ZZ withholds 15% of each payment, 150 USD (600 ZZD), 1,800 USD in the year: **7,200 ZZD** credited. ZZ's
tax: 15% of 12,000 USD = 48,000 ZZD = **7,200 ZZD**, so nothing more is due. Without a bank account
the pension reaches her as cash, and the withholding comes out of that. When nothing can be collected, nothing is credited
and the return bills the whole **7,200 ZZD**.

**A ZZ account holding USD** (:class:`TestAnAccountInAnotherCurrency`). Rae (74) lives in ZY with a ``zz_rif`` of
150,000 USD, which pays its minimum, 150,000 / (90 - 74) = 9,375 USD in the year. ZZ withholds 15% of each payment:
1,406.25 USD = **5,625 ZZD** credited; its tax is 15% of 37,500 ZZD = **5,625 ZZD**, nothing more due.

**A resident's pension withheld at payment in a one-country model** (:class:`TestWithholdingInAOneCountryModel`).
Pia lives in ZZ, the model's only country, and a ZZ pension pays her 1,000 ZZD a month. A ZZ that withholds 10% from
a resident's pension when it is paid takes 100 ZZD a month, **1,200 ZZD** credited; ZZ's tax is 10% of 12,000 =
1,200, so nothing more is due. Without that rule nothing is withheld and the whole **1,200** is due.

**A ZZ job paying USD** (:class:`TestAJobInAnotherCurrency`). Pat lives in ZZ and earns 48,000 USD a year from a ZZ
job with a withholding policy: the 5% ZZ pension contribution, 2,400 USD, is **9,600 ZZD** of contributions on the
return.
"""

import dataclasses
import unittest
import warnings
from unittest import mock

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..account.registered import RegisteredAccount
from ..checks import assert_conservation
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RIF
from .stub_countries.zz import ZZTaxSystem, zz_nonresident


def _model() -> LifeModel:
    return LifeModel(start_year=2030, end_year=2030, seed=1, checks="strict", config=stub_fx_config())


def _person(model, name, age, country, **kwargs) -> Person:
    return Person(Family(model), name, age, 65, Spending(model, base_annual=0.0), country=country, **kwargs)


def _run(test, model) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()
    test.assertEqual(model.invariant_violations, [])
    assert_conservation(model, monthly=True)


def _withheld(model):
    frame = model.ledger.to_frame()
    return frame[frame.cause == "ZZ non-resident tax withheld"]


class TestAPensionInAnotherCurrency(unittest.TestCase):
    def _run(self, bank: bool):
        nonresident = zz_nonresident(at_payment={"account", "pension"})
        zz, _zy = register_stub_countries(self, zz=ZZTaxSystem(nonresident=nonresident))
        model = _model()
        ann = _person(model, "Ann", 70, "ZY")
        if bank:
            BankAccount(ann, company="ZY Bank", balance=50_000, interest_pct=0.0)
        Pension(ann, company="ZZ Fund", vesting_years=0, benefit_annual=12_000, jurisdiction="ZZ", currency="USD")
        _run(self, model)
        return zz, ann, model

    def test_the_withholding_is_credited_in_the_systems_currency(self):
        zz, ann, model = self._run(bank=True)
        withheld = _withheld(model)
        self.assertEqual(len(withheld), 12)
        self.assertAlmostEqual(withheld.amount.sum(), 12 * 150 * 8, places=6)  # from her ZYD bank
        self.assertAlmostEqual(ann.profile("ZZ").withheld[2030], 7_200.0, places=6)
        result = zz.settled[(2030, ann.unique_id)][0]
        self.assertAlmostEqual(result.detail.nonresident_tax, 7_200.0, places=6)
        self.assertAlmostEqual(result.withheld, 7_200.0, places=6)
        self.assertAlmostEqual(result.balance_due, 0.0, places=6)

    def test_it_is_withheld_from_cash_without_a_bank_account(self):
        zz, ann, model = self._run(bank=False)
        self.assertAlmostEqual(_withheld(model).amount.sum(), 12 * 150 * 8, places=6)  # from her cash, in ZYD
        self.assertAlmostEqual(ann.profile("ZZ").withheld[2030], 7_200.0, places=6)
        self.assertAlmostEqual(zz.settled[(2030, ann.unique_id)][0].balance_due, 0.0, places=6)

    def test_only_what_was_collected_is_credited(self):
        """Nothing can be taken from her: the whole tax is due on the return."""
        with mock.patch.object(Person, "deduct_from_bank_accounts", lambda _, amount, **details: amount):
            zz, ann, model = self._run(bank=False)
        self.assertTrue(_withheld(model).empty)
        self.assertEqual(ann.profile("ZZ").withheld.get(2030, 0.0), 0.0)
        result = zz.settled[(2030, ann.unique_id)][0]
        self.assertAlmostEqual(result.withheld, 0.0, places=6)
        self.assertAlmostEqual(result.balance_due, 7_200.0, places=6)


class TestAnAccountInAnotherCurrency(unittest.TestCase):
    def test_the_withholding_is_credited_in_the_systems_currency(self):
        zz, _zy = register_stub_countries(self)
        kind = dataclasses.replace(ZZ_RIF, rules=dataclasses.replace(ZZ_RIF.rules, currencies=("ZZD", "USD")))
        model = _model()
        rae = _person(model, "Rae", 74, "ZY", birth="1956-01")
        BankAccount(rae, company="ZY Bank", balance=10_000, interest_pct=0.0)
        rif = RegisteredAccount(rae, kind, balance=150_000, opening_room=0.0, growth_pct=0.0, currency="USD")
        _run(self, model)
        self.assertAlmostEqual(rif.balance, 150_000 - 9_375, places=6)
        withheld = _withheld(model)
        self.assertEqual(set(withheld.currency), {"USD"})
        self.assertAlmostEqual(withheld.amount.sum(), 1_406.25, places=6)
        self.assertAlmostEqual(rae.profile("ZZ").withheld[2030], 5_625.0, places=6)
        result = zz.settled[(2030, rae.unique_id)][0]
        self.assertAlmostEqual(result.detail.nonresident_tax, 5_625.0, places=6)
        self.assertAlmostEqual(result.balance_due, 0.0, places=6)


class TestWithholdingInAOneCountryModel(unittest.TestCase):
    def _run(self, pct):
        zz, _zy = register_stub_countries(self, zz=ZZTaxSystem(resident_withholding_pct=pct))
        model = _model()
        pia = _person(model, "Pia", 70, "ZZ")
        BankAccount(pia, company="ZZ Bank", balance=5_000, interest_pct=0.0)
        Pension(pia, company="ZZ Fund", vesting_years=0, benefit_annual=12_000, jurisdiction="ZZ")
        _run(self, model)
        self.assertFalse(model.multi_country)
        return zz.settled[(2030, pia.unique_id)][0], model

    def test_a_system_withholds_from_a_residents_pension_when_it_is_paid(self):
        result, model = self._run(10.0)
        frame = model.ledger.to_frame()
        withheld = frame[frame.cause == "ZZ tax withheld at payment"]
        self.assertEqual(len(withheld), 12)
        self.assertAlmostEqual(withheld.amount.sum(), 1_200.0, places=6)
        self.assertEqual(
            tuple(round(v, 6) for v in (result.total, result.withheld, result.balance_due)), (1_200.0, 1_200.0, 0.0)
        )

    def test_a_system_that_does_not_declare_it_is_not_asked(self):
        result = self._run(None)[0]
        self.assertEqual(
            tuple(round(v, 6) for v in (result.total, result.withheld, result.balance_due)), (1_200.0, 0.0, 1_200.0)
        )


class TestAJobInAnotherCurrency(unittest.TestCase):
    def test_the_pension_contributions_are_recorded_in_the_systems_currency(self):
        from ..countries.us.payroll_deductions import PayrollDeductions

        register_stub_countries(self)
        model = _model()
        pat = _person(model, "Pat", 40, "ZZ")
        BankAccount(pat, company="ZZ Bank", balance=0.0, interest_pct=0.0)
        Job(
            pat,
            company="ZZ Works",
            salary=Salary(model, base_annual=48_000),
            payroll=PayrollDeductions(withholding="w4_default"),
            currency="USD",
        )
        _run(self, model)
        self.assertAlmostEqual(pat.profile("ZZ").contributions[2030], 9_600.0, places=6)


if __name__ == "__main__":
    unittest.main()
