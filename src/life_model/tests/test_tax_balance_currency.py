# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The U.S. balance due is kept in dollars for a person whose own currency is another.

**The household.** Ann, 40, single, is constructed in ZZ (so her own currency, that of her cash, debt and return
balances, is ZZD) with a 40,000 ZZD bank, and moves to Texas in January 2026. There she earns $120,000 at a U.S. job
withholding a flat 5% ($6,000 a year), and opens an empty USD bank. The rate is 4 ZZD per dollar. Kid, 20, also of
ZZ, is her heir.

**The 2026 U.S. return, by hand.** Taxable income 120,000 - 16,100 (the 2026 standard deduction) = 103,900:
10% x 12,400 + 12% x 38,000 + 22% x 53,500 = 1,240 + 4,560 + 11,770 = **$17,570** of income tax, less the $6,000
withheld: **$11,570** due, accrued in December to ``TaxDue:<Ann>`` in dollars.

**April 2027.** The balance is paid from the ZZD bank: 11,570 x 4 = **46,280 ZZD** leave it, converted, and
**$11,570** reach the label, which clears it. Posting the balance in ZZD instead would clear $11,570 of it with
46,280 "ZZD" and break conservation by 34,710 ZZD.

**A death in February 2027.** The $11,570 passes to Kid with the estate, still in dollars, and Kid pays it in April.

**Held back until April.** Until it is paid, the balance is held back from optional payments funded from the bank, in
the payment currency (ZZD): 11,570 x 4 = **46,280 ZZD**, plus the tax 2027's income so far still owes (converted
too), not 11,570 "ZZD".
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import FlatWithholding
from ..ledger import household_balance_sheet
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..policies import available_cash_after_tax, unit_tax_holdback
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config

DUE = 11_570.0


class TestAUSBalanceForAZZDPerson(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_fx_config())
        family = Family(self.model)
        self.ann = Person(family, "Ann", 40, 65, Spending(self.model, base_annual=0), country="ZZ")
        self.kid = Person(family, "Kid", 20, 65, Spending(self.model, base_annual=0), country="ZZ")
        self.zzd_bank = BankAccount(self.ann, company="ZZ Bank", balance=40_000, interest_pct=0.0)
        BankAccount(self.kid, company="Kid Bank", balance=100_000, interest_pct=0.0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.ann.move("TX")
        BankAccount(self.ann, company="US Bank", balance=0, interest_pct=0.0)
        Job(
            self.ann,
            company="US Co",
            salary=Salary(self.model, base_annual=120_000),
            payroll=PayrollDeductions(withholding=FlatWithholding(pct=5)),
        )
        self.assertEqual(self.ann.currency, "ZZD")

    def _step_to(self, year: int, month: int) -> None:
        """Step through ``month`` of ``year``."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (self.model.year, self.model.month) <= (year, month) and self.model.running:
                self.model.step()

    def _label_entries(self, label: str):
        frame = self.model.ledger.to_frame()
        return frame[(frame.from_account == label) | (frame.to_account == label)]

    def test_the_balance_is_accrued_and_paid_in_dollars(self):
        due = f"TaxDue:{self.ann.unique_id}"
        self._step_to(2027, 1)
        self.assertAlmostEqual(self.ann.taxes_owed, DUE, places=2)
        sheet = household_balance_sheet(self.model)
        self.assertEqual(sheet.currencies[due], "USD")
        self.assertAlmostEqual(sheet.lines[due], -DUE, places=2)
        self._step_to(2027, 12)  # strict checks: conservation holds in USD and ZZD
        entries = self._label_entries(due)
        self.assertEqual(set(entries.currency), {"USD"})
        april = entries[(entries.year == 2027) & (entries.month == 4)]
        self.assertAlmostEqual(april.amount.sum(), DUE, places=2)
        frame = self.model.ledger.to_frame()
        bank = f"BankAccount:{self.zzd_bank.unique_id}"
        paid = frame[(frame.year == 2027) & (frame.month == 4) & (frame.from_account == bank)]
        self.assertEqual(set(paid.currency), {"ZZD"})
        self.assertAlmostEqual(paid.amount.sum(), DUE * 4, places=2)

    def test_the_balance_is_held_back_in_the_payment_currency(self):
        self._step_to(2027, 1)
        unit = PaymentUnit.for_member(self.ann)
        self.assertEqual(unit.currency, "ZZD")
        unpaid = unit.expected_unpaid_tax()
        self.assertAlmostEqual(unit_tax_holdback(unit), DUE * 4 + unpaid, places=6)
        cash = unit.bank_account_balance
        self.assertAlmostEqual(available_cash_after_tax(self.ann), cash - DUE * 4 - unpaid, places=6)
        self._step_to(2027, 4)
        self.assertAlmostEqual(unit_tax_holdback(unit), unit.expected_unpaid_tax(), places=6)

    def test_the_balance_passes_to_the_heir_in_dollars(self):
        self._step_to(2027, 1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.step()  # February
            self.ann.die()
        heir_due = f"TaxDue:{self.kid.unique_id}"
        self.assertAlmostEqual(self.kid.taxes_owed, DUE, places=2)
        self.assertEqual(household_balance_sheet(self.model).currencies[heir_due], "USD")
        self._step_to(2027, 4)
        self.assertEqual(self.kid.taxes_owed, 0.0)
        self._step_to(2027, 12)  # strict checks through the year
        self.assertEqual(set(self._label_entries(heir_due).currency), {"USD"})


if __name__ == "__main__":
    unittest.main()
