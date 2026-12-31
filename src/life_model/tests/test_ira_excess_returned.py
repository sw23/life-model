# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What comes out of an IRA when a contribution over the year's limit is returned in December, on the published 2026 year
of the packaged ``tax_years`` table.

* The contribution comes out with its net income (IRC §408(d)(4)(C)): the contribution x (adjusted closing balance -
  adjusted opening balance) / adjusted opening balance, over the time it was in the IRA, counting what was put in and
  taken out meanwhile (Treas. Reg. §1.408-11(a)-(b); Pub. 590-A, Worksheet 1-4). A loss makes it negative. The year's last
  contributions come back first (§1.408-11(c)(2)), from the IRA they went to (§1.408-11(c)(3)).
* The net income is income of the year of the contribution (§408(d)(4), last sentence), without the 10% additional tax
  (§72(t)(2)(A)(ix)), and is no distribution for the saver's credit (§25B(d)(2)(C)(i)).
* A contribution that is returned counts as never made, so neither was its conversion to a Roth IRA.

2026: 7,500 (8,600 from 50); a single person's Roth contribution is phased out from 153,000 to 168,000. An IRA here grows
by the same factor each month, so 21% a year is 10% in six months."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_roth_iras
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..countries.us.profile import us_profile
from ..countries.us.tax.returned_contributions import RETURNED_IRA_CONTRIBUTIONS
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..work.job import Job, Salary
from .test_ira_compensation import without_returned_causes


class _Case(unittest.TestCase):
    def setUp(self):
        self.start(3_000)

    def start(self, wages, *, end_year=2026, age=40):
        self.model = LifeModel(start_year=2026, end_year=end_year, checks="strict")
        self.alex = Person(Family(self.model), "Alex", age, 80, Spending(self.model, 0), state="TX")
        BankAccount(self.alex, company="Bank", balance=100_000, interest_pct=0)
        salary = Salary(self.model, base_annual=wages, raise_pct=0)
        Job(self.alex, company="Co", role="Clerk", salary=salary)

    def ira(self, kind, amount=0.0, *, growth_pct=0.0, **position):
        account = kind(self.alex, growth_pct=growth_pct, **position)
        self.assertEqual(account.contribute(amount), amount)
        return account

    def months(self, count):
        for _ in range(count):
            self.model.step()

    @property
    def filed(self):
        (filed,) = self.model.tax_returns.for_year(2026)
        return filed

    def returned(self):
        """The year's returned contributions and their net income, from the ledger."""
        entries = [e for e in self.model.ledger.entries if "excess" in (e.cause or "")]
        principal = sum(e.amount for e in entries if e.cause in RETURNED_IRA_CONTRIBUTIONS)
        return principal, sum(e.amount for e in entries) - principal


class TestNetIncome(_Case):
    def test_the_regulation_s_first_example(self):
        # An IRA of 4,800 takes 1,600, of which 400 is returned when it is worth 7,600: 400 x 1,200 / 6,400 = 75.
        self.start(1_200)
        roth = self.ira(RothIRA, 1_600, balance=4_800, growth_pct=18.75)
        self.model.step_year()
        principal, income = self.returned()
        self.assertAlmostEqual(principal, 400)
        self.assertAlmostEqual(income, 75)
        self.assertAlmostEqual(roth.balance, 7_600 - 475)
        self.assertAlmostEqual(roth.contribution_basis, 4_800 + 1_200)

    def test_it_is_taxed_without_the_additional_tax(self):
        bank = self.alex.bank_accounts[0]
        roth = self.ira(RothIRA, 7_500, growth_pct=12)
        self.model.step_year()
        self.assertAlmostEqual(roth.balance, 3_000 * 1.12)
        # 4,500 x 12% = 540 of income.
        self.assertAlmostEqual(self.filed.agi, 3_540)
        self.assertEqual(self.filed.total_penalties, 0)
        self.assertAlmostEqual(bank.balance, 100_000 + 5_040 + 3_000 - self.filed.total_tax, places=2)
        self.assertEqual(us_profile(self.alex).retirement_distribution_history.get(2026, 0), 0)

    def test_a_traditional_ira(self):
        ira = self.ira(TraditionalIRA, 7_500, growth_pct=12)
        self.model.step_year()
        self.assertAlmostEqual(ira.balance, 3_000 * 1.12)
        self.assertAlmostEqual(self.filed.adjustments["ira_deduction"], 3_000)
        self.assertAlmostEqual(self.filed.agi, 540)
        self.assertAlmostEqual(ira.nondeductible_basis, 0)

    def test_the_last_contributions_come_back_first(self):
        # 2,000 in January grows to 2,200 by July, when 2,000 more makes 4,200; that grows by 420. 1,500 is over 2,500:
        # 1,500 x 420 / 4,200 = 150.
        self.start(2_500)
        roth = self.ira(RothIRA, 2_000, growth_pct=21)
        self.months(6)
        roth.contribute(2_000)
        self.model.step_year()
        principal, income = self.returned()
        self.assertAlmostEqual(principal, 1_500)
        self.assertAlmostEqual(income, 150)
        self.assertAlmostEqual(roth.balance, 4_620 - 1_650)

    def test_a_withdrawal_in_the_meantime(self):
        # 6,000 grows to 6,600, less 2,200, and the 4,400 left to 4,840: 2,000 x (4,840 + 2,200 - 6,000) / 6,000.
        self.start(4_000)
        roth = self.ira(RothIRA, 6_000, growth_pct=21)
        self.months(6)
        withdraw_from_roth_iras(self.alex, 2_200)
        self.model.step_year()
        self.assertAlmostEqual(self.returned()[1], 2_000 * 1_040 / 6_000)
        self.assertAlmostEqual(roth.balance, 4_840 - 2_000 * 7_040 / 6_000)

    def test_a_loss(self):
        for kind in (RothIRA, TraditionalIRA):
            with self.subTest(kind=kind.__name__):
                self.start(3_000)
                ira = self.ira(kind, 7_500, growth_pct=-20)
                self.model.step_year()
                self.assertAlmostEqual(ira.balance, 2_400)
                self.assertAlmostEqual(self.returned()[0], 4_500)
                self.assertAlmostEqual(self.returned()[1], -900)
                # A loss on a returned contribution is not deducted.
                self.assertAlmostEqual(self.filed.agi, 0 if kind is TraditionalIRA else 3_000)

    def test_every_year(self):
        # What stays is what 3,000 a year alone would have grown to.
        self.start(3_000, end_year=2035, age=60)
        roth = self.ira(RothIRA, growth_pct=7)
        self.alex.savings_policy = SavingsPolicy(cash_floor=10_000, sweep_to=roth)
        self.model.run()
        self.assertAlmostEqual(roth.balance, sum(3_000 * 1.07**years for years in range(1, 11)), places=2)
        self.assertAlmostEqual(roth.contribution_basis, 30_000)


class TestTheRothIncomeLimit(_Case):
    def test_the_net_income_counts_in_the_income_limit(self):
        # 160,500 of pay allows (168,000 - 160,500) / 15,000 x 7,500 = 3,750 of the 7,500, which earned 10%. The net income
        # of what is returned is in the MAGI too: with 3,940 returned it is 160,894, which allows 3,553, rounded up to
        # 3,560 (Pub. 590-A Worksheet 2-2).
        self.start(160_500)
        roth = self.ira(RothIRA, 7_500, growth_pct=10)
        self.model.step_year()
        principal, income = self.returned()
        self.assertAlmostEqual(principal, 3_940)
        self.assertAlmostEqual(income, 394)
        self.assertAlmostEqual(self.filed.agi, 160_894)
        self.assertAlmostEqual(roth.balance, 3_560 * 1.1)
        self.assertAlmostEqual(roth.contribution_basis, 3_560)

    def test_without_growth(self):
        self.start(160_500)
        roth = self.ira(RothIRA, 7_500)
        self.model.step_year()
        self.assertAlmostEqual(roth.balance, 3_750)
        self.assertAlmostEqual(self.filed.agi, 160_500)


class TestAConvertedContribution(_Case):
    """An excess that is in a Roth IRA by a conversion comes out of that one."""

    def test_within_the_year(self):
        # 4,000 to the traditional IRA, converted, and 3,500 to the Roth IRA: the law leaves 3,000 in all.
        traditional, roth = self.ira(TraditionalIRA, 4_000), self.ira(RothIRA)
        self.months(5)
        convert_to_roth(self.alex, 4_000, source=traditional, target=roth)
        roth.contribute(3_500)
        self.model.step_year()
        self.assertAlmostEqual(roth.balance, 3_000)
        self.assertAlmostEqual(roth.contribution_basis, 0)
        self.assertAlmostEqual(roth.conversion_basis, 3_000)
        self.assertAlmostEqual(self.returned()[0], 4_500)
        # Wages 3,000, less 3,000 deducted, and 3,000 converted.
        self.assertAlmostEqual(self.filed.adjustments["ira_deduction"], 3_000)
        self.assertAlmostEqual(self.filed.agi, 3_000)
        self.assertAlmostEqual(traditional.nondeductible_basis, 0)

    def test_a_conversion_every_december(self):
        self.start(3_000, end_year=2027)
        traditional, roth = self.ira(TraditionalIRA), self.ira(RothIRA)
        self.alex.add_contribution_plan(ContributionPlan(traditional, amount_annual="max"))
        self.alex.roth_conversion_policy = RothConversionPolicy(amount_annual=20_000)
        self.model.run()
        self.assertAlmostEqual(roth.balance, 6_000)
        self.assertAlmostEqual(roth.conversion_basis, 6_000)
        self.assertAlmostEqual(traditional.balance, 0)

    def test_with_its_net_income(self):
        # 4,000 grows to 4,400, converted in July, and to 4,840: 1,000 comes out with 210. The 3,300 converted for the
        # rest is income, and the 210.
        traditional, roth = self.ira(TraditionalIRA, 4_000, growth_pct=21), self.ira(RothIRA, growth_pct=21)
        self.months(6)
        convert_to_roth(self.alex, 4_400, source=traditional, target=roth)
        self.model.step_year()
        self.assertAlmostEqual(self.returned()[1], 210)
        self.assertAlmostEqual(roth.balance, 3_630)
        self.assertAlmostEqual(roth.conversion_basis, 3_300)
        self.assertAlmostEqual(self.filed.agi, 3_000 - 3_000 + 3_300 + 210)

    def test_what_the_traditional_ira_still_has_goes_first(self):
        traditional, roth = self.ira(TraditionalIRA, 4_000), self.ira(RothIRA)
        self.months(5)
        convert_to_roth(self.alex, 3_600, source=traditional, target=roth)
        self.model.step_year()
        self.assertAlmostEqual(traditional.balance, 0)
        self.assertAlmostEqual(roth.balance, 3_000)

    def test_a_conversion_before_the_contribution(self):
        # 5,000 of older money is converted in January; the 4,000 of June is drawn out again. None of it is in the Roth.
        self.start(3_000, age=62)
        traditional, roth = self.ira(TraditionalIRA, balance=5_000), self.ira(RothIRA)
        self.months(1)
        convert_to_roth(self.alex, 5_000, source=traditional, target=roth)
        self.months(4)
        traditional.contribute(4_000)
        self.alex.receive_cash(traditional.distribute(4_000), from_account=traditional)
        self.model.step_year()
        self.assertAlmostEqual(roth.balance, 5_000)
        self.assertAlmostEqual(self.filed.adjustments["ira_deduction"], 3_000)

    def test_nondeductible_money_in_another_ira(self):
        # Of 10,000 in all the IRAs, 2,000 is basis, so 800 of the 4,000 converted is not taxed. Without the 1,000 that is
        # returned it is 3,000 of 9,000: 3,000 x 2,000 / 9,000 = 666.67, and 1,333.33 of basis is left (Form 8606).
        older = self.ira(TraditionalIRA, balance=6_000, nondeductible_basis=2_000)
        traditional, roth = self.ira(TraditionalIRA, 4_000), self.ira(RothIRA)
        self.months(5)
        convert_to_roth(self.alex, 4_000, source=traditional, target=roth)
        self.model.step_year()
        self.assertAlmostEqual(self.filed.agi, 3_000 - 3_000 + 3_000 - 2_000 / 3)
        self.assertAlmostEqual(older.nondeductible_basis + traditional.nondeductible_basis, 4_000 / 3)
        self.assertAlmostEqual(roth.conversion_basis, 3_000)

    def test_the_check_reports_an_excess_left_in_the_roth_ira(self):
        self.test_a_conversion_every_december()
        self.assertEqual(check_model(self.model, only=["contribution_limits"]), [])
        without_returned_causes(self.model)
        found = check_model(self.model, only=["contribution_limits"])
        self.assertEqual([v.year for v in found], [2026, 2027])
        self.assertIn("over the year's compensation: 7,500.00 contributed, limit 3,000.00", found[0].message)


if __name__ == "__main__":
    unittest.main()
