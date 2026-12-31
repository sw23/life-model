# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The IRA of a U.S. citizen who lives in the stub country ZY (8 ZYD to the dollar): what a Roth conversion adds to the U.S.
return and what a contribution takes off it are in the IRA's money, whatever the owner's."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries
from .test_us_cross_border import _model, _run

DOLLARS = {"jurisdiction": "US", "currency": "USD"}


class TestAUSPersonAbroad(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)
        self.model = _model()
        self.sam = Person(Family(self.model), "Sam", 40, 65, Spending(self.model, 0), country="ZY", citizenships=["US"])
        salary = Salary(self.model, base_annual=20_000 * 8, raise_pct=0)
        Job(self.sam, company="ZY Works", role="Clerk", salary=salary, jurisdiction="ZY")
        self.local = BankAccount(self.sam, company="ZY Bank", balance=800_000, interest_pct=0)

    def agi(self) -> float:
        _run(self, self.model)
        (filed,) = self.model.tax_returns.for_year(2026)
        return filed.agi

    def ira(self, **position) -> TraditionalIRA:
        return TraditionalIRA(self.sam, growth_pct=0, **DOLLARS, **position)

    def test_a_conversion_is_income_in_the_ira_s_dollars(self):
        ira = self.ira(balance=50_000)
        roth = RothIRA(self.sam, growth_pct=0, **DOLLARS)
        self.model.step()
        self.assertEqual(convert_to_roth(self.sam, 40_000, source=ira, target=roth), 40_000)
        self.assertAlmostEqual(self.agi(), 20_000 + 40_000)

    def test_its_basis_is_not_taxed(self):
        # 10,000 of the 50,000 is basis: a fifth of the 40,000.
        ira = self.ira(balance=50_000, nondeductible_basis=10_000)
        self.model.step()
        convert_to_roth(self.sam, 40_000)
        self.assertAlmostEqual(self.agi(), 20_000 + 32_000)
        self.assertAlmostEqual(ira.nondeductible_basis, 2_000)

    def test_the_roth_ira_it_opens_is_a_dollar_account(self):
        self.ira(balance=50_000)
        self.model.step()
        convert_to_roth(self.sam, 40_000)
        (roth,) = self.sam.roth_iras
        self.assertEqual((roth.currency, roth.jurisdiction.country), ("USD", "US"))
        self.assertAlmostEqual(roth.balance, 40_000)

    def test_a_contribution_from_an_account_in_the_local_currency(self):
        ira = self.ira()
        self.model.step()
        self.local.balance -= 8_000
        self.assertAlmostEqual(ira.contribute(8_000, from_account=self.local), 8_000)
        cost = 1 - self.model.fx.cost_pct / 100
        self.assertAlmostEqual(ira.balance, 1_000 * cost)
        self.assertAlmostEqual(self.agi(), 20_000 - 1_000 * cost)

    def test_a_contribution_over_the_compensation_that_was_converted(self):
        # 1,000 of pay in the year: 6,500 of the 7,500 comes back out of the Roth IRA, and was never converted.
        self.sam.jobs[0].salary.base = 1_000 * 8
        ira = self.ira()
        ira.contribute(7_500)
        self.model.step()
        roth = RothIRA(self.sam, growth_pct=0, **DOLLARS)
        convert_to_roth(self.sam, 7_500, target=roth)
        self.assertAlmostEqual(self.agi(), 1_000)
        self.assertAlmostEqual(roth.balance, 1_000)


if __name__ == "__main__":
    unittest.main()
