# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two stub tax systems through the tax coordinator (the packs are in :mod:`.stub_countries`).

ZZ (ZZD) taxes residents at a flat 10% and non-residents at a 15% final tax on ZZ-source pensions and pre-tax
draws, settling in March. ZY (ZYD) taxes residents at 10% up to 10,000 ZYD and 30% above, credits foreign tax up
to the ZY tax on the same income (one category), and settles in May. Both accrue the year's tax in December and
pay it in their settlement month of the next year, in their own currency. Each household is retired, 70, with
banks paying no interest, so the pensions are its only income. The rates are fixed: 2 ZYD per ZZD (2.5 in March
2027), 4 ZZD and 8 ZYD per USD.

Worksheet (2026)
================

**A ZZ resident** with a 48,000 ZZD ZZ pension (4,000 a month):

* ZZ: 10% x 48,000 = **4,800 ZZD**, accrued to ``TaxDue:<id>:ZZ`` in December, paid in March 2027 from the ZZD
  bank. ZY does not connect (never resident) and the U.S. is dropped (non-resident, no U.S.-source income).

**A ZY resident** with the same ZZ pension (48,000 ZZD = 96,000 ZYD) and a 12,000 ZYD ZY pension:

* ZZ, first (source-only): 15% x 48,000 = **7,200 ZZD**, reported as foreign tax ``("ZZ", "pension")``, which the
  coordinator hands ZY in ZYD at the year's average rate (2 all year): 7,200 x 2 = 14,400 ZYD.
* ZY, second (residence): income 12,000 + 96,000 = 108,000 ZYD.

  * tax = 10% x 10,000 + 30% x 98,000 = 1,000 + 29,400 = 30,400;
  * the ZY tax on the same (foreign) income = 30,400 - tax(12,000) = 30,400 - (1,000 + 600) = 28,800 (30% of
    96,000: the pension is all in the 30% bracket);
  * credit = min(14,400, 28,800) = 14,400 (15% of the pension);
  * ZY total = 30,400 - 14,400 = **16,000 ZYD**: the pension's 30% (28,800) less its 15% credit, plus the ZY
    pension's 1,600.
* Settlement: 7,200 ZZD to ``TaxDue:<id>:ZZ`` paid in March 2027 from the ZZD bank (the banks in a bill's currency
  pay first, so nothing is converted); 16,000 ZYD to ``TaxDue:<id>:ZY`` paid in May 2027 from the ZYD bank.
* The ZYD bank: 100,000 - 2 x 6,000 of spending - 16,000 = **72,000 ZYD**. The ZZD bank: 50,000 + 2 x 48,000 of ZZ
  pension + the ZY pension converted (6,000 in 2026; 5,500 + 1,000 / 2.5 = 5,900 in 2027) - 7,200 = **150,700
  ZZD**.
* 2027 has the same income, but ZY converts each pension payment at its own month's rate: March 2027's 4,000 ZZD
  is 10,000 ZYD, so ZY's income is 110,000, its tax 1,000 + 30% x 100,000 = 31,000 and the limit 31,000 - 1,600 =
  29,400. ZZ's 7,200 ZZD is converted at 2027's average rate: divided by the mean ZZD per ZYD, (11 x 1/2 + 1/2.5) /
  12 = 5.9 / 12, it is 7,200 x 12 / 5.9 = 14,644.07 ZYD, all credited: ZY 2027 = **16,355.93 ZYD**.

(The ZY pension is paid into the primary bank, the ZZD one, converted into ZZD; the deposit leaves the tax figures
untouched.)

**The marginal cost of a 1,000 ZZD draw from the ZZ pension**, for that ZY resident in July 2026 (six months
booked: 24,000 ZZD and 6,000 ZYD), in the payment currency, ZYD:

* without it: ZZ 3,600 ZZD = 7,200 ZYD; ZY income 6,000 + 48,000 = 54,000, tax 1,000 + 13,200 = 14,200, limit
  14,200 - 600 = 13,600, credit 7,200, ZY 7,000; together **14,200 ZYD**;
* with it: ZZ +150 ZZD = +300 ZYD; ZY +30% x 2,000 = +600 less a credit of +300 = +300;
* marginal cost = 300 + 300 = **600 ZYD** (with the rest of the tax unchanged).

**The credit's limit**: a ZY resident with only a 4,800 ZZD ZZ pension (9,600 ZYD): ZZ 720 ZZD = 1,440 ZYD; ZY tax
10% x 9,600 = 960, limit 960 - tax(0) = 960, credit min(1,440, 960) = 960, ZY total **0**.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..tax.income import IncomeEntry, IncomeType
from ..tax_system import NONRESIDENT, RESIDENT, Segment
from .stub_countries import ZYTaxSystem, ZZTaxSystem, register_stub_countries, stub_fx_config


def _household(case: unittest.TestCase, country: str, *, zz_pension: float, zy_pension: float = 0.0, run=True):
    """``(model, person, banks, log, zz, zy)``: a retiree living in ``country`` (ZZ or ZY) with a ZZ pension (and
    a ZY one), a ZZD bank (and, in ZY, a ZYD bank), run 2026-2027 with strict checks (``run=False``: built, not
    run)."""
    log: list = []
    zz, zy = register_stub_countries(case, zz=ZZTaxSystem(log=log), zy=ZYTaxSystem(log=log))
    model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_fx_config())
    person = Person(Family(model), "Rae", 70, 65, Spending(model, base_annual=6000), country=country)
    # The ZZD bank is the primary one (opened first), which the ZZ pension is paid into. A ZY resident's bills and
    # taxes are paid in ZYD from the ZY bank (equal yields: drawn first by name).
    banks = {"ZZD": BankAccount(person, company="ZZ Bank", balance=50000, interest_pct=0.0, currency="ZZD")}
    if country == "ZY":
        banks["ZYD"] = BankAccount(person, company="ZY Bank", balance=100000, interest_pct=0.0, currency="ZYD")
    Pension(person, company="ZZ Fund", vesting_years=0, benefit_annual=zz_pension, jurisdiction="ZZ", currency="ZZD")
    if zy_pension:
        Pension(
            person, company="ZY Fund", vesting_years=0, benefit_annual=zy_pension, jurisdiction="ZY", currency="ZYD"
        )
    if run:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
    return model, person, banks, log, zz, zy


def _rows(model, **where):
    frame = model.ledger.to_frame()
    for column, value in where.items():
        frame = frame[frame[column] == value]
    return frame


class TestAResidentOfZZ(unittest.TestCase):
    def test_pays_only_zz(self):
        model, person, _, log, zz, zy = _household(self, "ZZ", zz_pension=48000.0)
        self.assertEqual([entry[:3] for entry in log], [("ZZ", "settle", 2026), ("ZZ", "settle", 2027)])
        result, inputs = zz.settled[(2026, person.unique_id)]
        self.assertAlmostEqual(result.total, 4800.0, places=6)
        self.assertEqual(result.detail.nonresident_tax, 0.0)
        self.assertEqual(dict(result.foreign_tax_paid_out), {})
        self.assertEqual(dict(inputs.foreign_tax), {})
        self.assertEqual(zy.settled, {})
        self.assertEqual(len(model.tax_returns), 0)  # no U.S. return
        sinks = set(model.ledger.to_frame().sink.dropna())
        self.assertIn("ZZ: revenue", sinks)
        self.assertFalse({sink for sink in sinks if sink.startswith(("ZY", "IRS"))})
        paid = _rows(model, to_account=f"TaxDue:{person.unique_id}:ZZ", kind="tax")
        self.assertEqual(list(zip(paid.year, paid.month, strict=True)), [(2027, 3)])
        self.assertAlmostEqual(paid.amount.sum(), 4800.0, places=2)
        self.assertEqual(set(paid.currency), {"ZZD"})


#: ZY's 2027 tax on the ZY resident (see the worksheet): 31,000 less ZZ's 7,200 ZZD at 2027's average rate.
ZY_2027 = 31_000 - 7_200 * 12 / 5.9


class TestAResidentOfZYWithAZZPension(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = unittest.TestCase()
        cls.model, cls.person, cls.banks, cls.log, cls.zz, cls.zy = _household(
            cls.case, "ZY", zz_pension=48000.0, zy_pension=12000.0
        )

    @classmethod
    def tearDownClass(cls):
        cls.case.doCleanups()

    def test_zz_takes_15_percent_and_zy_30_percent_less_a_15_percent_credit(self):
        uid = self.person.unique_id
        zz, zz_inputs = self.zz.settled[(2026, uid)]
        self.assertAlmostEqual(zz.total, 7200.0, places=6)
        self.assertAlmostEqual(zz.detail.nonresident_income, 48000.0, places=6)
        self.assertEqual(zz.detail.resident_tax, 0.0)
        self.assertEqual(dict(zz.foreign_tax_paid_out), {("pension", "ZZ"): 7200.0})
        self.assertEqual(dict(zz_inputs.foreign_tax), {})
        zy, zy_inputs = self.zy.settled[(2026, uid)]
        # The coordinator hands ZY the ZZ tax in ZYD, keyed (country, category).
        self.assertEqual(dict(zy_inputs.foreign_tax), {("ZZ", "pension"): 14400.0})
        self.assertAlmostEqual(zy.detail.income, 108000.0, places=6)
        self.assertAlmostEqual(zy.detail.foreign_income, 96000.0, places=6)
        self.assertAlmostEqual(zy.detail.tax, 30400.0, places=6)
        self.assertAlmostEqual(zy.detail.credit_limit, 28800.0, places=6)  # 30% of the pension
        self.assertAlmostEqual(zy.foreign_tax_credit, 14400.0, places=6)  # 15% of the pension
        self.assertAlmostEqual(zy.total, 16000.0, places=6)
        self.assertEqual((zz.currency, zy.currency), ("ZZD", "ZYD"))

    def test_the_systems_run_source_first_then_residence(self):
        uid = self.person.unique_id
        self.assertEqual(
            self.log,
            [("ZZ", "settle", 2026, uid), ("ZY", "settle", 2026, uid), ("ZZ", "settle", 2027, uid),
             ("ZY", "settle", 2027, uid)],
        )  # fmt: skip

    def test_each_system_settles_in_its_own_month_and_currency(self):
        uid = self.person.unique_id
        ledger = self.model.ledger
        zz_due, zy_due = f"TaxDue:{uid}:ZZ", f"TaxDue:{uid}:ZY"
        self.assertEqual((ledger.currency_of(zz_due), ledger.currency_of(zy_due)), ("ZZD", "ZYD"))
        accrued = _rows(self.model, from_account=zz_due, year=2026)
        self.assertEqual(set(accrued.month), {12})
        self.assertAlmostEqual(accrued.amount.sum(), 7200.0, places=2)
        accrued = _rows(self.model, from_account=zy_due, year=2026)
        self.assertEqual(set(accrued.month), {12})
        self.assertAlmostEqual(accrued.amount.sum(), 16000.0, places=2)
        zz_paid = _rows(self.model, to_account=zz_due, kind="tax")
        self.assertEqual(list(zip(zz_paid.year, zz_paid.month, strict=True)), [(2027, 3)])
        zy_paid = _rows(self.model, to_account=zy_due, kind="tax")
        self.assertEqual(list(zip(zy_paid.year, zy_paid.month, strict=True)), [(2027, 5)])
        self.assertAlmostEqual(zy_paid.amount.sum(), 16000.0, places=2)
        self.assertEqual(set(zy_paid.currency), {"ZYD"})
        # The ZZD balance is paid from the ZZD bank, the bank in the bill's currency, and cleared in full: nothing is
        # converted.
        self.assertAlmostEqual(zz_paid.amount.sum(), 7200.0, places=2)
        self.assertEqual(set(zz_paid.currency), {"ZZD"})
        self.assertEqual(set(zz_paid.from_account), {f"BankAccount:{self.banks['ZZD'].unique_id}"})
        settled = _rows(self.model, cause="2026 balance due")
        self.assertFalse(settled.to_account.astype(str).str.startswith("FX:").any())
        # The ZYD bank: 100,000 less two years' 6,000 of spending and the 16,000; the ZZD bank: see the worksheet.
        self.assertAlmostEqual(self.banks["ZYD"].balance, 72000.0, places=2)
        self.assertAlmostEqual(self.banks["ZZD"].balance, 150700.0, places=2)
        # 2027's balances are owed at the end of the run, each in its own currency (ZY's: see the worksheet).
        self.assertAlmostEqual(self.person.tax_balances[zz_due], 7200.0, places=2)
        self.assertAlmostEqual(self.person.tax_balances[zy_due], ZY_2027, places=2)
        self.assertAlmostEqual(ZY_2027, 16_355.93, places=2)
        self.assertAlmostEqual(self.zy.settled[(2027, uid)][0].detail.income, 110000.0, places=6)
        self.assertEqual((self.person.taxes_owed, self.person.tax_refund_due), (0.0, 0.0))


class TestMarginalCost(unittest.TestCase):
    def test_a_draw_from_the_zz_pension_costs_the_hand_computed_sum(self):
        model, person, _, _, _, _ = _household(self, "ZY", zz_pension=48000.0, zy_pension=12000.0, run=False)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _ in range(6):
                model.step()
        self.assertEqual((model.year, model.month), (2026, 7))
        coordinator = PaymentUnit.for_member(person).coordinator
        self.assertEqual(coordinator.unit.currency, "ZYD")
        # The source system first, then the residence system; the U.S. (non-resident, no U.S.-source income) and its
        # connection are dropped.
        self.assertEqual([system.country for system in coordinator.systems()], ["ZZ", "ZY"])
        connections = coordinator.connections()
        self.assertEqual(connections["ZZ"][0].segments, (Segment(NONRESIDENT),))
        self.assertEqual(connections["ZY"][0].segments, (Segment(RESIDENT),))
        self.assertEqual(connections["US"][0].segments, (Segment(NONRESIDENT),))
        self.assertAlmostEqual(coordinator.tax_with(), 14200.0, places=6)
        draw = IncomeEntry(IncomeType.PENSION, 1000.0, currency="ZZD", source_country="ZZ")
        self.assertAlmostEqual(coordinator.marginal_cost(person, [draw]), 600.0, places=6)
        # A draw ZZ does not tax a non-resident on (ZY-source) is ZY's 30% alone.
        local = IncomeEntry(IncomeType.PENSION, 1000.0, currency="ZYD", source_country="ZY")
        self.assertAlmostEqual(coordinator.marginal_cost(person, [local]), 300.0, places=6)


class TestTheCreditLimit(unittest.TestCase):
    def test_the_credit_is_at_most_the_zy_tax_on_the_same_income(self):
        _, person, _, _, zz, zy = _household(self, "ZY", zz_pension=4800.0)
        foreign, _ = zz.settled[(2026, person.unique_id)]
        self.assertAlmostEqual(foreign.total, 720.0, places=6)
        result, inputs = zy.settled[(2026, person.unique_id)]
        self.assertEqual(dict(inputs.foreign_tax), {("ZZ", "pension"): 1440.0})
        self.assertAlmostEqual(result.detail.tax, 960.0, places=6)
        self.assertAlmostEqual(result.detail.credit_limit, 960.0, places=6)
        self.assertAlmostEqual(result.foreign_tax_credit, 960.0, places=6)
        self.assertAlmostEqual(result.total, 0.0, places=6)


if __name__ == "__main__":
    unittest.main()
