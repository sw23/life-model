# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year's Form 8606: what of an IRA distribution or a Roth conversion is not taxed, on the published 2026 year of the
packaged ``tax_years`` table.

* IRC §408(d)(2): a year's distributions are one distribution, and the value of the IRAs and the investment in them are
  those of the close of the year. Form 8606, Part I: the year's nondeductible contributions (line 1) and the basis from
  before (line 2) over the value of all the traditional IRAs on December 31 (line 6) with the year's distributions and
  conversions (lines 7 to 9) is the untaxed share (lines 10 to 12); line 14 is the basis left.
* Pub. 590-B, "Contribution and distribution in the same year": the income that limits the deduction counts the
  distributions as Worksheet 1-1 taxes them, with all the year's contributions as basis, and its line 8 is the untaxed
  part unless the form's basis (line 5) is less.

2026: 7,500 (8,600 from 50); a covered single person's deduction is phased out from 81,000 to 91,000. An IRA here grows by
the same factor each month, so 21% a year is 10% in six months."""

import unittest

from ..account.bank import BankAccount
from ..charity.donation import Donation, DonationType
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.person_rules import withdraw_from_roth_iras, withdraw_from_traditional_iras
from ..countries.us.policies import RothConversionPolicy, convert_to_roth
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..policies import ContributionPlan
from ..work.job import Job, Salary


class _Case(unittest.TestCase):
    def start(self, wages, *, end_year=2026, age=40, covered=True):
        self.model = LifeModel(start_year=2026, end_year=end_year, checks="strict")
        self.family = Family(self.model)
        self.alex = self.person("Alex", wages, age=age, covered=covered)

    def person(self, name, wages, *, age=40, covered=True) -> Person:
        """Somebody with ``wages``, all taxed; ``covered`` by a 401(k) that takes after-tax money."""
        person = Person(self.family, name, age, 90, Spending(self.model, 0), state="TX")
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        if wages:
            job = Job(
                person, company=f"{name} Co", role="Clerk", salary=Salary(self.model, base_annual=wages, raise_pct=0)
            )
            if covered:
                Job401kAccount(job, after_tax_contrib_pct=1, growth_pct=0)
        return person

    def ira(self, *, growth_pct=0, person=None, **position) -> TraditionalIRA:
        return TraditionalIRA(person or self.alex, growth_pct=growth_pct, **position)

    def months(self, count):
        for _ in range(count):
            self.model.step()

    def finish(self):
        while not self.model.is_finished:
            self.model.step()
        self.assertEqual(check_model(self.model), [])

    def filed(self, year=2026):
        (filed,) = self.model.tax_returns.for_year(year)
        return filed

    def basis(self, person=None) -> float:
        return sum(ira.nondeductible_basis for ira in (person or self.alex).traditional_iras)


class TestANondeductibleContributionConvertedInTheYear(_Case):
    def test_in_any_month(self):
        for month in (1, 5, 11):
            with self.subTest(converted_after=month):
                self.start(300_000)
                ira, roth = self.ira(), RothIRA(self.alex, growth_pct=0)
                ira.contribute(7_500)
                self.months(month)
                convert_to_roth(self.alex, 7_500, source=ira, target=roth)
                self.finish()
                self.assertAlmostEqual(self.filed().agi, 300_000)
                self.assertAlmostEqual(self.basis(), 0)
                self.assertAlmostEqual(roth.conversion_basis, 7_500)

    def test_the_contribution_comes_after_the_conversion(self):
        # Of 100,000 (90,000 on December 31 and 10,000 converted) 7,500 is basis: 750 of the 10,000 is not taxed.
        self.start(300_000)
        older, new, roth = self.ira(balance=92_500), self.ira(), RothIRA(self.alex, growth_pct=0)
        self.months(2)
        convert_to_roth(self.alex, 10_000, source=older, target=roth)
        self.months(6)
        new.contribute(7_500)
        self.finish()
        self.assertAlmostEqual(self.filed().agi, 300_000 + 9_250)
        self.assertAlmostEqual(self.basis(), 6_750)

    def test_every_year_by_a_policy(self):
        self.start(300_000, end_year=2029)
        ira = self.ira()
        self.alex.add_contribution_plan(ContributionPlan(ira, amount_annual="max"))
        self.alex.roth_conversion_policy = RothConversionPolicy(amount_annual=20_000)
        self.finish()
        for year in range(2026, 2030):
            self.assertAlmostEqual(self.filed(year).agi, 300_000, msg=year)
        self.assertAlmostEqual(self.basis(), 0)

    def test_drawn_from_the_roth_ira_in_the_same_year(self):
        # Nothing of the conversion was income, so the 10% additional tax of its first five years has no base
        # (§408A(d)(3)(F)).
        self.start(300_000)
        ira, roth = self.ira(), RothIRA(self.alex, growth_pct=0)
        ira.contribute(7_500)
        self.months(1)
        convert_to_roth(self.alex, 7_500, source=ira, target=roth)
        self.months(3)
        self.assertEqual(withdraw_from_roth_iras(self.alex, 7_500), 7_500)
        self.finish()
        self.assertAlmostEqual(self.filed().agi, 300_000)
        self.assertAlmostEqual(self.filed().total_penalties, 0)

    def test_each_spouse_has_a_form_of_their_own(self):
        # Kim's 92,500 of older money does not dilute Alex's basis.
        self.start(300_000)
        kim = self.person("Kim", 0)
        self.alex.get_married(kim)
        self.ira(person=kim, balance=92_500)
        for person in (self.alex, kim):
            self.ira(person=person).contribute(7_500)
        self.months(1)
        for person in (self.alex, kim):
            convert_to_roth(person, 7_500)
        self.finish()
        self.assertAlmostEqual(self.filed().agi, 300_000 + 7_500 * 0.925)
        self.assertAlmostEqual(self.basis(), 0)
        self.assertAlmostEqual(self.basis(kim), 7_500 * 0.925)


class TestTheYearEndValue(_Case):
    def test_a_distribution_before_the_year_s_growth(self):
        # 100,000 with 20,000 of basis grows to 110,000 by July, less 11,000, and the 99,000 left to 108,900. Line 10 is
        # 20,000 / (108,900 + 11,000).
        self.start(0, age=62)
        self.ira(balance=100_000, nondeductible_basis=20_000, growth_pct=21)
        self.months(6)
        withdraw_from_traditional_iras(self.alex, 11_000)
        self.finish()
        untaxed = 11_000 * 20_000 / 119_900
        self.assertAlmostEqual(self.filed().agi, 11_000 - untaxed)
        self.assertAlmostEqual(self.basis(), 20_000 - untaxed)

    def test_the_additional_tax_goes_by_the_taxed_part(self):
        self.start(0, age=40)
        self.ira(balance=100_000, nondeductible_basis=20_000, growth_pct=21)
        self.months(6)
        withdraw_from_traditional_iras(self.alex, 11_000)
        self.finish()
        self.assertAlmostEqual(self.filed().total_penalties, (11_000 - 11_000 * 20_000 / 119_900) / 10)

    def test_no_basis(self):
        self.start(0, age=62)
        self.ira(balance=100_000, growth_pct=21)
        self.months(6)
        withdraw_from_traditional_iras(self.alex, 11_000)
        self.finish()
        self.assertEqual(self.filed().agi, 11_000)


class TestMoreBasisThanMoney(_Case):
    """Line 10 is at most 1: with more basis than the IRAs are worth at the year end with the year's distributions, nothing
    of what comes out is taxed, and the rest of the basis stays (line 14)."""

    def year(self, ira):
        roth = RothIRA(self.alex, growth_pct=0)
        self.months(3)
        convert_to_roth(self.alex, 10_000, source=ira, target=roth)
        self.months(3)
        withdraw_from_traditional_iras(self.alex, 20_000)
        self.finish()
        self.assertAlmostEqual(self.filed().agi, 0)
        self.assertEqual(self.filed().total_penalties, 0)
        self.assertEqual([lot.taxable for lot in roth.conversions.lots], [0])

    def test_from_the_start(self):
        self.start(0)
        ira = self.ira(balance=50_000)
        ira.nondeductible_basis = 60_000
        self.year(ira)
        self.assertAlmostEqual(ira.balance, 20_000)
        self.assertAlmostEqual(self.basis(), 60_000 - 30_000)

    def test_after_a_loss_in_the_year(self):
        # When the money comes out, 80,000 of basis is a share of what the IRA holds; by December it is all of it.
        self.start(0)
        ira = self.ira(balance=100_000, nondeductible_basis=80_000, growth_pct=-60)
        self.year(ira)
        self.assertLess(ira.balance + 30_000, 80_000)
        self.assertAlmostEqual(self.basis(), 80_000 - 30_000)

    def test_with_contributions_of_the_year(self):
        # 300,000 of wages in a workplace plan: the 7,500 are basis too.
        self.start(300_000)
        ira = self.ira(balance=50_000)
        ira.nondeductible_basis = 60_000
        ira.contribute(7_500)
        roth = RothIRA(self.alex, growth_pct=0)
        convert_to_roth(self.alex, 10_000, source=ira, target=roth)
        self.finish()
        self.assertAlmostEqual(self.filed().agi, 300_000)
        self.assertAlmostEqual(self.basis(), 60_000 + 7_500 - 10_000)

    def test_a_conversion_to_the_top_of_a_bracket(self):
        self.start(0)
        ira = self.ira(balance=50_000)
        ira.nondeductible_basis = 60_000
        self.alex.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=12)
        self.finish()
        self.assertEqual(ira.balance, 0)
        self.assertAlmostEqual(self.filed().agi, 0)
        self.assertAlmostEqual(self.basis(), 10_000)


class TestAContributionDeductibleInPart(_Case):
    def converted(self, wages, amount):
        """Alex has 42,500 in an IRA, puts in 7,500 and converts ``amount``."""
        self.start(wages)
        self.ira(balance=42_500).contribute(7_500)
        self.months(1)
        convert_to_roth(self.alex, amount)
        self.finish()
        return self.filed()

    def test_the_worksheet_s_untaxed_part(self):
        # Worksheet 1-1: 7,500 / 50,000 x 10,000 = 1,500 is not taxed, so the MAGI is 77,500 + 8,500 = 86,000, which allows
        # 7,500 x 5,000 / 10,000 = 3,750. The 3,750 not deducted is over the 1,500 (Form 8606 line 5).
        filed = self.converted(77_500, 10_000)
        self.assertAlmostEqual(filed.adjustments["ira_deduction"], 3_750)
        self.assertAlmostEqual(filed.agi, 86_000 - 3_750)
        self.assertAlmostEqual(self.basis(), 3_750 - 1_500)

    def test_the_form_s_untaxed_part_when_its_basis_is_less(self):
        # Worksheet 1-1: 7,500 / 50,000 x 45,000 = 6,750, a MAGI of 44,750 + 38,250 = 83,000, and 6,000 deducted. The basis
        # is 1,500, less than 6,750, so lines 6 to 12 give 1,500 / 50,000 x 45,000 = 1,350.
        filed = self.converted(44_750, 45_000)
        self.assertAlmostEqual(filed.adjustments["ira_deduction"], 6_000)
        self.assertAlmostEqual(filed.agi, 44_750 + 45_000 - 1_350 - 6_000)
        self.assertAlmostEqual(self.basis(), 150)

    def test_all_of_it_deductible(self):
        filed = self.converted(40_000, 10_000)
        self.assertAlmostEqual(filed.adjustments["ira_deduction"], 7_500)
        self.assertAlmostEqual(filed.agi, 40_000 + 10_000 - 7_500)
        self.assertAlmostEqual(self.basis(), 0)


class TestACharitableDistribution(_Case):
    """Alex, 72, gives 10,000 of an IRA of 100,000 with 20,000 of basis to charity and takes out 5,000."""

    def year(self, contributed):
        self.start(120_000, age=72)
        ira = self.ira(balance=100_000, nondeductible_basis=20_000)
        Donation(self.alex, "Charity", 10_000, donation_type=DonationType.QCD, end_year=2026)
        ira.contribute(contributed)
        self.months(3)
        withdraw_from_traditional_iras(self.alex, 5_000)
        self.finish()
        return 120_000 + 5_000 - self.filed().agi

    def test_with_a_contribution_that_is_not_deductible(self):
        # Pub. 590-B, Worksheet 1-1. Line 3: 20,000 + 8,000. Line 4: 93,000. Line 5 has the gift: 15,000. Line 7: 28,000 /
        # 108,000. Line 8: 3,888.89 untaxed, and as much less basis on line 14 of the form.
        untaxed = self.year(8_000)
        self.assertAlmostEqual(untaxed, 15_000 * 28_000 / 108_000)
        self.assertAlmostEqual(self.basis(), 28_000 - untaxed)

    def test_without_one(self):
        # Form 8606 alone, whose line 7 leaves the gift out: 5,000 x 20,000 / (85,000 + 5,000).
        untaxed = self.year(0)
        self.assertAlmostEqual(untaxed, 5_000 * 20_000 / 90_000)
        self.assertAlmostEqual(self.basis(), 20_000 - untaxed)


class TestFillingABracket(_Case):
    """A conversion to the top of the 24% bracket, 201,775 of taxable income for a single person in 2026, counts what of it
    the year's form leaves untaxed and the contributions the return does not let Alex deduct."""

    def filled(self, wages, balance):
        self.start(wages)
        ira, self.roth = self.ira(balance=balance), RothIRA(self.alex, growth_pct=0)
        self.alex.add_contribution_plan(ContributionPlan(ira, amount_annual="max"))
        self.alex.roth_conversion_policy = RothConversionPolicy(fill_bracket_pct=24)
        self.finish()
        return self.filed().taxable_income

    def test_to_the_top(self):
        self.assertAlmostEqual(self.filled(130_000, 200_000), 201_775, delta=0.5)
        # 217,875 of AGI less 130,000 is the taxed part of the conversion: 200,000 / 207,500 of it.
        self.assertAlmostEqual(self.roth.conversion_basis, 87_875 * 207_500 / 200_000, delta=1)

    def test_a_conversion_that_is_not_taxed_needs_no_room(self):
        self.assertAlmostEqual(self.filled(250_000, 0), 250_000 - 16_100)
        self.assertAlmostEqual(self.roth.conversion_basis, 7_500)


if __name__ == "__main__":
    unittest.main()
