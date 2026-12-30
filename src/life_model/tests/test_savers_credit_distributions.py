# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which distributions reduce the contributions the saver's credit counts (IRC §25B(d)(2); Form 8880, line 4).

One single filer of 62 in 2025 with 23,000 of wages and 1,150 put into a Roth IRA: AGI up to 23,750 is in the 50% band, so
the credit is 575 without a distribution, and half of what is left of the 1,150 with one.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.filing_unit import USFilingUnit
from ..countries.us.policies import convert_to_roth
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType


class SaversCreditCase(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2025, end_year=2026)
        self.person = self._person("Alex")
        self.roth = RothIRA(self.person, balance=60000, growth_pct=0)
        self._save()

    def _person(self, name, family=None):
        person = Person(family or Family(self.model), name, 62, 100, Spending(self.model, 0))
        BankAccount(person, company="Bank", balance=50000, interest_pct=0)
        return person

    def _save(self, wages=23000):
        self.person.income.add_wages(ordinary_amount=wages, fica_wages=wages)
        self.roth.contribute(1150)

    def _credit(self, *members, status=FilingStatus.SINGLE):
        taxes = USFilingUnit(list(members) or [self.person], status).get_income_taxes_due()
        return taxes.credits_detail.get("savers_credit", 0.0)


class TestCountedDistributions(SaversCreditCase):
    def test_without_one(self):
        self.assertAlmostEqual(self._credit(), 575)

    def test_a_pension(self):
        # A plan under §401(a) is a qualified retirement plan (§4974(c)(1)).
        self.person.income.add(IncomeType.PENSION, 500, source="pension")
        self.assertAlmostEqual(self._credit(), 325)

    def test_a_pension_payment_that_returns_contributions(self):
        # 600 received, 200 of it the employee's own after-tax money: all of it is a distribution.
        self.person.income.add_excluding(IncomeType.PENSION, 600, {"US": 200}, source="pension")
        self.assertAlmostEqual(self._credit(), 275)

    def test_a_roth_ira_withdrawal(self):
        self.roth.withdraw(500)
        self.assertAlmostEqual(self._credit(), 325)

    def test_a_roth_ira_withdrawal_with_taxed_earnings_counts_once(self):
        young = self._person("Kim")
        roth = RothIRA(young, balance=1000, contribution_basis=600, growth_pct=0)
        young.income.add_wages(ordinary_amount=23000, fica_wages=23000)
        TraditionalIRA(young, balance=0, growth_pct=0).contribute(1150)
        young.age = 40
        roth.withdraw(700)  # 600 of contributions, 100 of earnings
        self.assertAlmostEqual(young.income.totals_by_type()[IncomeType.PRETAX_DISTRIBUTION], 100)
        self.assertAlmostEqual(self._credit(young), 225)

    def test_a_401k_with_roth_and_after_tax_money(self):
        plan = Job401kAccount(
            owner=self.person, roth_balance=1000, after_tax_balance=1000, after_tax_basis=750, growth_pct=0
        )
        plan.distribute_roth(400)
        self.assertAlmostEqual(self._credit(), 375)
        plan.distribute_after_tax(200)  # 150 of contributions, 50 of earnings
        self.assertAlmostEqual(self._credit(), 275)

    def test_a_traditional_ira_withdrawal_that_returns_basis(self):
        TraditionalIRA(self.person, balance=10000, nondeductible_basis=5000, growth_pct=0).distribute(500)
        self.assertAlmostEqual(self._credit(), 325)

    def test_a_spouse_s_distribution_counts_on_a_joint_return(self):
        # Form 8880, line 4: both spouses' amounts in both columns.
        spouse = self._person("Sam", self.person.family)
        self.person.get_married(spouse)
        spouse_roth = RothIRA(spouse, balance=5000, growth_pct=0)
        spouse.income.add_wages(ordinary_amount=20000, fica_wages=20000)
        joint = FilingStatus.MARRIED_FILING_JOINTLY
        self.assertAlmostEqual(self._credit(self.person, spouse, status=joint), 575)
        spouse_roth.withdraw(500)
        self.assertAlmostEqual(self._credit(self.person, spouse, status=joint), 325)

    def test_a_withdrawal_being_sized_counts(self):
        # A withdrawal of 500 to pay the tax adds 10% of it and takes back half of it in credit.
        unit = USFilingUnit([self.person], FilingStatus.SINGLE)
        before, after = unit.get_income_taxes_due(), unit.get_income_taxes_due(500)
        self.assertAlmostEqual(after.credits_detail["savers_credit"], 325)
        self.assertAlmostEqual((after.federal - after.credits) - (before.federal - before.credits), 50 + 250)

    def test_the_two_years_before_count(self):
        # §25B(d)(2)(B)(ii): an untaxed withdrawal of the year before.
        self.roth.withdraw(500)
        self.model.step_year()
        self.model.step()
        self._save()
        self.assertAlmostEqual(self._credit(), 325)


class TestDistributionsLeftOut(SaversCreditCase):
    def test_a_conversion_to_a_roth_ira(self):
        # §25B(d)(2)(C)(ii).
        TraditionalIRA(self.person, balance=10000, growth_pct=0)
        convert_to_roth(self.person, 500)
        self.assertAlmostEqual(self._credit(), 575)

    def test_a_conversion_that_returns_basis(self):
        TraditionalIRA(self.person, balance=10000, nondeductible_basis=5000, growth_pct=0)
        convert_to_roth(self.person, 500)
        self.assertAlmostEqual(self._credit(), 575)

    def test_a_conversion_inside_a_401k(self):
        Job401kAccount(owner=self.person, pretax_balance=5000, growth_pct=0).convert_pretax_to_roth(500)
        self.assertAlmostEqual(self._credit(), 575)

    def test_an_ira_inherited_from_a_parent(self):
        self.person.income.add(IncomeType.PRETAX_DISTRIBUTION, 500, source="inherited")
        self.assertAlmostEqual(self._credit(), 575)

    def test_a_pension_of_another_country(self):
        # A plan under §401(a) is a trust created or organized in the United States.
        self.person.income.add(IncomeType.PENSION, 500, source="pension", source_country="CA")
        self.assertAlmostEqual(self._credit(), 575)

    def test_a_pension_rolled_into_an_ira(self):
        ira = TraditionalIRA(self.person, balance=0, growth_pct=0)
        Pension(
            self.person,
            company="Old Employer",
            vesting_years=0,
            benefit_annual=6000,
            start_age=60,
            lump_sum=True,
            lump_sum_amount=50000,
            rollover_account=ira,
        ).pre_step()
        self.assertEqual(ira.balance, 50000)
        self.assertAlmostEqual(self._credit(), 575)


if __name__ == "__main__":
    unittest.main()
