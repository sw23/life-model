# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The currency-aware waterfall: bills in their currencies, banks in another currency converted, income
deposited converted, the tax hold-back across systems.

**The household.** Rae, 70, lives in ZZ (payment currency ZZD) and spends 30,000 ZZD a year (2,500 a month). She has a
ZYD bank opened first (20,000 ZYD; the primary bank her income lands in) and a ZZD bank (30,000 ZZD), neither
paying interest. The banks in a bill's currency pay first, so her ZZD bills come from the ZZD bank until it runs out,
then from the ZYD bank, converted. A ZZ pension pays 24,000 ZZD a year (2,000 a month).
Rates: 2 ZYD per ZZD (2.5 in March 2027); every conversion costs a 1% spread. ZZ taxes residents 10% and accrues the
year's tax in December, paid in March.

**January 2026, by hand.**

* The pension's 2,000 ZZD lands in the ZYD bank converted: 2,000 x 0.99 x 2 = **3,960 ZYD**.
* The 2,500 ZZD of spending is paid from the ZZD bank, in the bill's currency, with no conversion: it ends the month at
  30,000 - 2,500 = **27,500 ZZD**, and the ZYD bank at 20,000 + 3,960 = **23,960 ZYD**.

**December 2026.** Twelve months of spending empty the ZZD bank (30,000 - 12 x 2,500 = **0**); the ZYD bank holds
20,000 + 12 x 3,960 = **67,520 ZYD**.

**January 2027.** The ZZD bank is empty, so the ZYD bank pays the 2,500 ZZD converted: it withdraws what converts into
2,500 ZZD, 2,500 x 2 / 0.99 = **5,050.51 ZYD**, posted to the sink in ZYD, and ends the month at 67,520 + 3,960 -
5,050.51 = **66,429.49 ZYD**.

**March 2027.** ZZ's 2026 tax, 10% x 24,000 = **2,400 ZZD**, is paid from the ZYD bank at March's 2.5:
2,400 x 2.5 / 0.99 = **6,060.61 ZYD** into the conversion, 2,400 ZZD into ``TaxDue:<id>:ZZ``, which clears it. Until
then the unit holds the 2,400 ZZD back from optional payments (``unit_tax_holdback``).

**Later.** The ZYD bank loses about 1,090 ZYD a month and lasts the run. Strict checks hold every year: conservation in
the reporting currency and in each currency on its own.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..policies import available_cash_after_tax, unit_tax_holdback
from .stub_countries import FX, ZZTaxSystem, register_stub_countries

SPREAD_PCT = 1.0


def _config() -> FinancialConfig:
    pairs = {pair: {"mode": "path", "rate": rate, "paths": dict(paths)} for pair, (rate, paths) in FX.items()}
    cfg = FinancialConfig()
    cfg.apply_scenario("stub-fx-spread", {"economy": {"fx": {"cost_pct": SPREAD_PCT, "pairs": pairs}}})
    return cfg


class TestAZZResidentWithAZYDBank(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self, zz=ZZTaxSystem())
        self.model = LifeModel(start_year=2026, end_year=2028, seed=1, checks="strict", config=_config())
        self.person = Person(Family(self.model), "Rae", 70, 65, Spending(self.model, base_annual=30_000), country="ZZ")
        self.zyd = BankAccount(self.person, company="A ZY Bank", balance=20_000, interest_pct=0.0, currency="ZYD")
        self.zzd = BankAccount(self.person, company="ZZ Bank", balance=30_000, interest_pct=0.0, currency="ZZD")
        Pension(
            self.person, company="ZZ Fund", vesting_years=0, benefit_annual=24_000, jurisdiction="ZZ", currency="ZZD"
        )

    def _rows(self, **where):
        frame = self.model.ledger.to_frame()
        for column, value in where.items():
            frame = frame[frame[column] == value]
        return frame

    def _step_to(self, year, month):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            while (self.model.year, self.model.month) != (year, month):
                self.model.step()

    def test_the_bank_in_another_currency_is_converted_and_income_deposited_converted(self):
        self.assertEqual(PaymentUnit.for_member(self.person).currency, "ZZD")
        self._step_to(2026, 2)  # January has run
        bank = f"BankAccount:{self.zyd.unique_id}"
        zzd_bank = f"BankAccount:{self.zzd.unique_id}"
        income = self._rows(to_account=bank, kind="benefit", year=2026, month=1)
        self.assertAlmostEqual(income.amount.sum(), 3_960.0, places=6)
        self.assertEqual(set(income.currency), {"ZYD"})
        # January 2026: the ZZD bill is paid from the ZZD bank, unconverted.
        spent = self._rows(from_account=zzd_bank, sink="living expenses", year=2026, month=1)
        self.assertAlmostEqual(spent.amount.sum(), 2_500.0, places=6)
        self.assertEqual(set(spent.currency), {"ZZD"})
        self.assertEqual(len(self._rows(from_account=bank, year=2026, month=1)), 0)
        self.assertAlmostEqual(self.zzd.balance, 27_500.0, places=6)
        self.assertAlmostEqual(self.zyd.balance, 23_960.0, places=6)
        # The unit's bank balance is in its currency: the ZYD bank at January's 2 per ZZD.
        unit = PaymentUnit.for_member(self.person)
        self.assertAlmostEqual(unit.bank_account_balance, self.zzd.balance + self.zyd.balance / 2, places=6)
        # January 2027: the ZZD bank is empty, so the ZYD bank pays the bill converted.
        self._step_to(2027, 1)
        self.assertEqual((self.zzd.balance, self.zyd.balance), (0.0, 67_520.0))
        self._step_to(2027, 2)
        spent = self._rows(from_account=bank, sink="living expenses", year=2027, month=1)
        self.assertAlmostEqual(spent.amount.sum(), 2_500 * 2, places=6)
        self.assertEqual(set(spent.currency), {"ZYD"})
        spread = self._rows(from_account=bank, kind="fx_cost", year=2027, month=1)
        self.assertAlmostEqual(spread.amount.sum(), 2_500 * 2 / 0.99 - 2_500 * 2, places=6)
        self.assertAlmostEqual(self.zyd.balance, 67_520 + 3_960 - 2_500 * 2 / 0.99, places=6)

    def test_the_zz_balance_is_held_back_then_paid_from_the_zyd_bank(self):
        self._step_to(2027, 2)
        label = f"TaxDue:{self.person.unique_id}:ZZ"
        self.assertAlmostEqual(self.person.tax_balances[label], 2_400.0, places=6)
        unit = PaymentUnit.for_member(self.person)
        self.assertAlmostEqual(unit_tax_holdback(unit), 2_400.0, places=6)
        cash = self.zzd.balance + self.zyd.balance / 2
        self.assertAlmostEqual(available_cash_after_tax(self.person), cash - 2_400.0, places=6)
        self._step_to(2027, 4)
        paid = self._rows(to_account=label, kind="tax")
        self.assertAlmostEqual(paid.amount.sum(), 2_400.0, places=6)
        self.assertEqual(set(paid.currency), {"ZZD"})
        converted = self._rows(
            from_account=f"BankAccount:{self.zyd.unique_id}", to_account="FX:ZYD", cause="2026 balance due"
        )
        self.assertAlmostEqual(converted.amount.sum(), 2_400 * 2.5 / 0.99, places=6)
        self.assertNotIn(label, self.person.tax_balances)

    def test_strict_checks_hold_per_currency_as_the_zzd_bank_runs_out(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()  # checks="strict": conservation per currency every year
        self.assertLess(self.zzd.balance, 0.01)
        self.assertGreater(self.zyd.balance, 0)
        zyd_bank = f"BankAccount:{self.zyd.unique_id}"
        self.assertGreater(len(self._rows(from_account=zyd_bank, sink="living expenses")), 0)
        self.assertEqual(self.person.debt, 0)


if __name__ == "__main__":
    unittest.main()
