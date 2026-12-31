# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""One HSA limit for a person's HSAs, and one family limit for a couple (IRC §223(b)(1)-(3), (5); IRS Pub. 969, "Rules for
married people"). Dollar amounts use the frozen fixture config: 4,000 self-only, 8,000 family, 1,000 catch-up from 55."""

import itertools
import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.hsa import HealthSavingsAccount, HSAType
from ..countries.us.payroll_deductions import PayrollDeductions
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..work.job import Job, Salary
from .spec_helpers import fixture_config

FAMILY, SELF = HSAType.FAMILY, HSAType.INDIVIDUAL


class _Household(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026, config=fixture_config(), checks="strict")
        self.family = Family(self.model)

    def person(self, name, age=40, **kwargs):
        person = Person(self.family, name, age=age, retirement_age=65, spending=Spending(self.model, 0), **kwargs)
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        return person

    def couple(self, ages=(40, 40)):
        alex, blake = self.person("Alex", ages[0]), self.person("Blake", ages[1])
        alex.get_married(blake)
        return alex, blake

    @staticmethod
    def hsa(person, coverage=SELF, plan=None, **kwargs):
        hsa = HealthSavingsAccount(person, hsa_type=coverage, growth_pct=0, **kwargs)
        if plan is not None:
            person.add_contribution_plan(ContributionPlan(hsa, amount_annual=plan, source="bank"))
        return hsa

    def job(self, person, **payroll):
        salary = Salary(self.model, base_annual=60_000)
        return Job(owner=person, company="Company", role="Role", salary=salary, payroll=PayrollDeductions(**payroll))

    def balances(self, *accounts):
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        return [round(account.balance, 2) for account in accounts]


class TestOnePerson(_Household):
    def test_two_hsas_share_one_limit(self):
        alex = self.person("Alex")
        first, second = self.hsa(alex, plan="max"), self.hsa(alex, plan="max")
        self.assertAlmostEqual(sum(self.balances(first, second)), 4000)

    def test_the_employers_money_and_payroll_count(self):
        alex = self.person("Alex", 56)
        self.job(alex, hsa_employee_annual=1200, hsa_employer_annual=600)
        first, second = self.hsa(alex), self.hsa(alex, plan="max")
        self.assertAlmostEqual(sum(self.balances(first, second)), 5000)
        self.assertGreater(first.balance, 0)

    def test_each_months_coverage_counts_once(self):
        # Self-only to June, a family's from July: half of each limit.
        alex = self.person("Alex")
        first = self.hsa(alex, plan="max", hdhp_end=(2026, 6))
        second = self.hsa(alex, FAMILY, plan="max", hdhp_start=(2026, 7))
        self.assertAlmostEqual(sum(self.balances(first, second)), 4000 / 2 + 8000 / 2)

    def test_an_override_is_the_accounts_own(self):
        alex = self.person("Alex")
        first = self.hsa(alex, plan="max", contribution_limit_annual=1500)
        second = self.hsa(alex, plan="max", contribution_limit_annual=2500)
        self.assertEqual(self.balances(first, second), [1500, 2500])

    def test_the_checker_adds_up_a_persons_hsas(self):
        self.model.checks = "off"
        alex = self.person("Alex")
        self.hsa(alex, plan="max", contribution_limit_annual=4000)
        self.hsa(alex, plan="max", contribution_limit_annual=1000)
        self.model.run()
        found = [v for v in check_model(self.model) if v.invariant == "contribution_limits"]
        self.assertEqual([round(v.amount, 2) for v in found], [1000])


class TestACouple(_Household):
    def test_both_at_the_most_have_half_each(self):
        alex, blake = self.couple()
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max")
        self.assertEqual(self.balances(*accounts), [4000, 4000])

    def test_family_coverage_of_one_counts_for_both(self):
        alex, blake = self.couple()
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, SELF, "max")
        self.assertEqual(self.balances(*accounts), [4000, 4000])

    def test_what_one_does_not_plan_to_use_is_the_others(self):
        for theirs, expected in ((None, [8000, 0]), (1000, [7000, 1000]), (6000, [4000, 4000])):
            with self.subTest(theirs=theirs):
                self.setUp()
                alex, blake = self.couple()
                accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, theirs)
                self.assertEqual(self.balances(*accounts), expected)

    def test_the_catch_up_is_each_spouses_own(self):
        alex, blake = self.couple((56, 40))
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max")
        self.assertEqual(self.balances(*accounts), [5000, 4000])

    def test_one_spouse_never_has_the_others_catch_up(self):
        alex, blake = self.couple((40, 56))
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY)
        self.assertEqual(self.balances(*accounts), [8000, 0])

    def test_the_employers_money_counts(self):
        alex, blake = self.couple()
        self.job(blake, hsa_employer_annual=1200)
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY)
        self.assertEqual(self.balances(*accounts), [6800, 1200])

    def test_two_self_only_plans_keep_their_own_limits(self):
        alex, blake = self.couple()
        accounts = self.hsa(alex, SELF, "max"), self.hsa(blake, SELF, "max")
        self.assertEqual(self.balances(*accounts), [4000, 4000])

    def test_only_months_when_both_are_covered_are_shared(self):
        # Blake's coverage ends in June: 6 months of 8,000 are shared, 6 are Alex's alone.
        alex, blake = self.couple()
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max", hdhp_end=(2026, 6))
        paid = self.balances(*accounts)
        self.assertAlmostEqual(sum(paid), 8000, places=1)
        self.assertAlmostEqual(paid[1], 2000, places=1)

    def test_a_wedding_shares_only_the_months_after_it(self):
        # April to December are shared, so each has 3/12 of 8,000 and half of 9/12.
        alex, blake = self.person("Alex"), self.person("Blake")
        accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max")
        for _ in range(2):
            self.model.step()
        alex.get_married(blake)  # in March
        while not self.model.is_finished:
            self.model.step()
        self.assertEqual(check_model(self.model), [])
        for account in accounts:
            self.assertAlmostEqual(account.balance, 2000 + 3000, places=2)

    def test_a_death_leaves_the_survivor_the_months_after_it(self):
        alex, blake = self.couple()
        blake.mortality_mode, blake.death_age, blake.death_month = MortalityMode.FIXED_AGE, 40, 6
        first, second = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max")
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        # Blake's 5 twelfths of a half are in by June; Alex has the rest of the shared months and all the later ones.
        self.assertAlmostEqual(second.balance, 5 / 12 * 4000, places=2)
        self.assertAlmostEqual(first.balance, 8000 - 5 / 12 * 4000, places=2)

    def test_the_order_does_not_matter(self):
        found = []
        for order in itertools.permutations((0, 1)):
            self.setUp()
            couple = self.couple((56, 40))
            self.job(couple[1], hsa_employee_annual=5000)
            accounts = [None, None]
            for index in order:
                accounts[index] = self.hsa(couple[index], FAMILY, "max" if index == 0 else None)
            found.append(self.balances(*accounts))
        self.assertEqual(found[0], found[1])
        self.assertAlmostEqual(sum(found[0]), 9000)

    def test_a_sweep_into_an_hsa_stops_at_the_limit(self):
        alex, blake = self.couple()
        first, second = self.hsa(alex, FAMILY), self.hsa(blake, FAMILY)
        alex.savings_policy = SavingsPolicy(cash_floor=0, sweep_to=first)
        blake.savings_policy = SavingsPolicy(cash_floor=0, sweep_to=second)
        self.assertLessEqual(sum(self.balances(first, second)), 8000)

    def test_the_checker_adds_up_a_couples_hsas(self):
        self.model.checks = "off"
        alex, blake = self.couple()
        for person in (alex, blake):
            self.hsa(person, FAMILY, "max", contribution_limit_annual=8000)
        self.model.run()
        found = [v for v in check_model(self.model) if v.invariant == "contribution_limits"]
        self.assertEqual([round(v.amount, 2) for v in found], [8000])
        self.assertIn("couple", found[0].message)


if __name__ == "__main__":
    unittest.main()
