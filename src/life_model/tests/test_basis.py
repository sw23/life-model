# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An account holds the rule its withdrawals follow for already-taxed money: contributions first, or pro rata."""

import unittest

from ..account.basis import Bucket, ContributionsFirst, ProRata, opening_basis
from ..countries.us.agents.hsa import HealthSavingsAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.plan529 import Plan529
from ..countries.us.agents.roth_ira import Conversions, RothIRA
from ..countries.us.agents.traditional_ira import Form8606Basis, TraditionalIRA
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending


class TestOpeningBasis(unittest.TestCase):
    def test_the_whole_balance_without_one(self):
        self.assertEqual(opening_basis(500, None), 500.0)
        self.assertEqual(opening_basis(500, 200), 200.0)

    def test_it_is_not_negative(self):
        with self.assertRaisesRegex(ValueError, "roth_basis -1.00 must not be negative"):
            opening_basis(500, -1, "roth_basis")

    def test_it_is_more_than_the_balance_after_a_loss(self):
        self.assertEqual(opening_basis(500, 501), 501.0)


class TestContributionsFirst(unittest.TestCase):
    def test_a_withdrawal_takes_contributions_before_earnings(self):
        basis = ContributionsFirst(300.0)
        self.assertEqual(basis.earnings(1_000.0), 700.0)
        self.assertEqual((basis.withdraw(200.0), basis.amount), (0.0, 100.0))
        self.assertEqual((basis.withdraw(250.0), basis.amount), (150.0, 0.0))

    def test_a_contribution_can_be_taken_back(self):
        basis = ContributionsFirst(300.0)
        basis.contribute(200.0)
        basis.contribute(-50.0)
        self.assertEqual(basis.amount, 450.0)
        basis.contribute(-900.0)
        self.assertEqual(basis.amount, 0.0)


class TestProRata(unittest.TestCase):
    def test_a_withdrawal_takes_both_in_proportion(self):
        basis = ProRata(600.0)
        self.assertAlmostEqual(basis.earnings_share(1_000.0), 0.4)
        self.assertAlmostEqual(basis.withdraw(500.0, 1_000.0), 200.0)
        self.assertAlmostEqual(basis.amount, 300.0)
        self.assertAlmostEqual(basis.earnings_share(500.0), 0.4)

    def test_nothing_is_earnings_after_a_loss(self):
        basis = ProRata(600.0)
        self.assertEqual((basis.earnings_share(400.0), basis.withdraw(400.0, 400.0), basis.amount), (0.0, 0.0, 0.0))

    def test_an_untracked_basis_has_no_earnings(self):
        basis = ProRata(None)
        basis.contribute(100.0)
        self.assertEqual((basis.withdraw(50.0, 100.0), basis.amount), (0.0, None))


class TestBucket(unittest.TestCase):
    def test_taking_adding_and_growing(self):
        bucket = Bucket(1_000.0, 600.0)
        self.assertEqual(bucket.grow(0.2), 200.0)
        self.assertAlmostEqual(bucket.earnings_share, 0.5)
        taken, earnings = bucket.take(400.0)
        self.assertEqual(taken, 400.0)
        self.assertAlmostEqual(earnings, 200.0)
        bucket.add(200.0)
        bucket.add(100.0, basis=False)
        self.assertAlmostEqual(bucket.balance, 1_100.0)
        self.assertAlmostEqual(bucket.basis.amount, 600.0)
        self.assertAlmostEqual(bucket.take(5_000.0)[0], 1_100.0)
        self.assertEqual(bucket.take(1.0), (0.0, 0.0))

    def test_money_without_basis_is_all_earnings(self):
        self.assertEqual(Bucket(1_000.0, 0.0).take(300.0), (300.0, 300.0))


class TestConversions(unittest.TestCase):
    def test_the_oldest_come_out_first_and_young_ones_are_counted(self):
        conversions = Conversions(100.0)
        conversions.add(200.0, 2024, taxable=150.0)
        self.assertEqual((conversions.amount, conversions.seasoned_amount(2026)), (300.0, 100.0))
        self.assertEqual(conversions.seasoned_amount(2029), 300.0)
        self.assertEqual(conversions.withdraw(200.0, 2026), (0.0, 75.0))
        self.assertEqual(conversions.withdraw(250.0, 2029), (150.0, 0.0))
        self.assertEqual(conversions.lots, [])


class TestForm8606(unittest.TestCase):
    def test_it_keeps_each_years_lines(self):
        form = Form8606Basis(1_000.0)
        form.start_year(2026)
        form.contribute(500.0)
        form.recover(300.0, 2026)
        form.recover(5_000.0, 2026)
        self.assertEqual((form.amount, form.at_year_start, form.recovered), (0.0, {2026: 1_000.0}, {2026: 1_500.0}))


class TestTheAccountsHoldTheirRule(unittest.TestCase):
    def setUp(self):
        model = LifeModel(start_year=2026, end_year=2026)
        self.person = Person(Family(model), "Alex", 40, 65, Spending(model, base_annual=0))

    def test_each_account(self):
        roth = RothIRA(self.person, balance=1_000, contribution_basis=300, conversion_basis=200)
        hsa = HealthSavingsAccount(self.person, balance=1_000, basis=400)
        college = Plan529(self.person, balance=1_000, basis=700)
        self.assertIsInstance(roth.basis, ContributionsFirst)
        self.assertEqual((roth.contribution_basis, roth.conversion_basis, roth.earnings), (300.0, 200.0, 500.0))
        self.assertIsInstance(hsa.basis, ContributionsFirst)
        self.assertEqual((hsa.contribution_basis, hsa.earnings), (400.0, 600.0))
        self.assertIsInstance(college.basis, ProRata)
        self.assertEqual((college.total_contributions, college.total_earnings), (700.0, 300.0))

    def test_a_401k_holds_three_kinds_of_money(self):
        plan = Job401kAccount(
            owner=self.person, pretax_balance=100, roth_balance=200, roth_basis=50, after_tax_balance=400
        )
        self.assertEqual(plan.balance, 700)
        self.assertEqual([plan.pretax.earnings_share, plan.roth_earnings_fraction], [1.0, 0.75])
        self.assertEqual((plan.roth_basis, plan.after_tax_basis), (50.0, 400.0))
        self.assertEqual(plan.withdraw(600), 600)
        self.assertEqual((plan.pretax_balance, plan.after_tax_balance, plan.roth_balance), (0, 0, 100))

    def test_an_ira_withdrawal_recovers_basis_from_all_the_owners_iras(self):
        first = TraditionalIRA(self.person, balance=600, nondeductible_basis=300)
        second = TraditionalIRA(self.person, balance=400, nondeductible_basis=100)
        first.distribute(500)
        self.assertIsNone(first.basis)
        self.assertAlmostEqual(first.nondeductible_basis, 150.0)
        self.assertAlmostEqual(second.nondeductible_basis, 50.0)
        self.assertAlmostEqual(first.basis_recovered[2026] + second.basis_recovered[2026], 200.0)


if __name__ == "__main__":
    unittest.main()
