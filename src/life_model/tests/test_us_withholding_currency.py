# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""U.S. withholding from a job paid in another currency: figured in dollars, posted in the job's currency.

**The household.** Alex, 40, single, lives in Texas (no state income tax) and works for a ZZ employer paying
400,000 ZZD a year (33,333.33 ZZD a month) under the default W-4 (``withholding: w4_default``). The rate is 4 ZZD
per dollar, except 5 in June 2026. 2026's published Pub. 15-T single table (standard schedule) and Step 1(g) amount
of $8,600 apply.

**A month at 4 ZZD per dollar, by hand.** 33,333.33 ZZD is $8,333.33; annualized $100,000, less $8,600 is $91,400.
The row over $57,900 gives $5,800 + 22% x $33,500 = $13,170 a year, **$1,097.50** a month, withheld as
1,097.50 x 4 = **4,390 ZZD**.

**June, at 5.** 33,333.33 ZZD is $6,666.67; annualized $80,000, less $8,600 is $71,400: $5,800 + 22% x $13,500 =
$8,770 a year, **$730.83** a month, withheld as 730.83 x 5 = **3,654.17 ZZD**.

**The year.** The W-2's federal withholding is 11 x $1,097.50 + $730.83 = **$12,803.33**, and the return's wages
are 11 x $8,333.33 + $6,666.67 = **$98,333.33**. Figured on the ZZD amounts as if they were dollars, the withholding
would be 103,134.25 a year (the 35% row), more than the year's tax.
"""

import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries, stub_fx_config

FEDERAL_SINK = "IRS: federal income tax"


class TestUSWithholdingFromAZZJob(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        config = stub_fx_config({"USD/ZZD": (4.0, {"2026-06": 5.0}), "USD/ZYD": (8.0, {}), "ZZD/ZYD": (2.0, {})})
        self.model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", config=config)
        self.alex = Person(Family(self.model), "Alex", 40, 65, Spending(self.model, base_annual=0), state="TX")
        BankAccount(self.alex, company="USD Bank", balance=20_000, interest_pct=0.0)
        self.job = Job(
            self.alex,
            company="ZZ Co",
            salary=Salary(self.model, base_annual=400_000),
            jurisdiction="ZZ",
            payroll=PayrollDeductions(withholding="w4_default"),
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.run()
        frame = self.model.ledger.to_frame()
        self.federal = frame[frame.sink == FEDERAL_SINK]

    def test_each_paycheck_withholds_the_dollar_figure_in_the_jobs_currency(self):
        self.assertEqual(self.job.currency, "ZZD")
        self.assertEqual(set(self.federal.currency), {"ZZD"})
        by_month = self.federal.groupby("month").amount.sum()
        self.assertEqual(len(by_month), 12)
        for month, amount in by_month.items():
            expected = 3_654.17 if month == 6 else 4_390.0
            self.assertAlmostEqual(amount, expected, places=2, msg=f"month {month}")

    def test_the_w2_records_the_dollars_withheld(self):
        tax_return = self.model.tax_returns[(2026, self.alex.unique_id)]
        self.assertAlmostEqual(tax_return.wages, 98_333.33, places=2)
        self.assertAlmostEqual(tax_return.federal_income_tax_withheld, 12_803.33, places=2)


if __name__ == "__main__":
    unittest.main()
