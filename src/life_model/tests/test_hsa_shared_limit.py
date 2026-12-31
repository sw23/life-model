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
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import MortalityMode, Person, Spending
from ..policies import ContributionPlan, SavingsPolicy
from ..spec.extract import spec_from_model
from ..work.job import Job, Salary
from .spec_helpers import fixture_config

FAMILY, SELF = HSAType.FAMILY, HSAType.INDIVIDUAL


class _Household(unittest.TestCase):
    end_year = 2026

    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=self.end_year, config=fixture_config(), checks="strict")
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

    def job(self, person, end=None, **payroll):
        salary = Salary(self.model, base_annual=60_000)
        payroll = PayrollDeductions(**payroll)
        return Job(owner=person, company="Company", role="Role", salary=salary, payroll=payroll, end_year=end)

    @staticmethod
    def dies(person, month, year=2026):
        person.mortality_mode, person.death_age = MortalityMode.FIXED_AGE, person.age + year - 2026
        person.death_month = month

    def paid_in(self, person, year):
        """What went into HSAs for ``person`` in ``year``."""
        entries = [e for e in self.model.ledger.entries if e.year == year and e.kind == "contribution"]
        return round(sum(e.amount for e in entries if e.agent_id == person.unique_id), 2)

    def violations(self):
        found = [v for v in check_model(self.model) if v.invariant == "contribution_limits"]
        return [(v.year, v.person_id, round(v.amount, 2)) for v in found]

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

    def test_an_override_above_half_leaves_the_other_the_rest(self):
        # An override is taken as given. With a catch-up of 1,000, Blake's 6,000 use 5,000 of the family limit.
        for age, expected in ((40, [2000, 6000]), (56, [3000, 6000])):
            with self.subTest(age=age):
                self.setUp()
                alex, blake = self.couple((40, age))
                accounts = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max", contribution_limit_annual=6000)
                self.assertEqual(self.balances(*accounts), expected)

    def test_an_override_above_half_that_the_bank_cannot_pay(self):
        # Blake has nothing to pay the 6,000 with, and Alex a month without cash.
        alex, blake = self.couple()
        for person in (alex, blake):
            person.bank_accounts[0].balance = 0
        first, second = self.hsa(alex, FAMILY, "max"), self.hsa(blake, FAMILY, "max", contribution_limit_annual=6000)
        self.model.step()
        alex.receive_cash(50_000, "gift")
        self.assertEqual(self.balances(first, second), [8000, 0])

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


class TestASpousesPlanThatCannotPay(_Household):
    """The half of the family limit kept for a spouse is what their plans can put in."""

    end_year = 2028

    def paid(self, *people, year=2027):
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        return [self.paid_in(person, year) for person in people]

    def test_a_payroll_plan_ends_with_the_job(self):
        for plan, expected in (("max", 4000), (2400, 2400)):
            with self.subTest(plan=plan):
                self.setUp()
                alex, blake = self.couple()
                self.job(blake, end=2026)
                self.hsa(alex, FAMILY, "max")
                hsa = self.hsa(blake, FAMILY)
                blake.add_contribution_plan(ContributionPlan(hsa, amount_annual=plan, source="payroll"))
                self.assertEqual(self.paid(alex, blake), [8000, 0])
                self.assertEqual(self.paid_in(alex, 2026), 8000 - expected)
                self.assertEqual(self.paid_in(blake, 2026), expected)

    def test_a_payroll_plan_ends_with_a_retirement(self):
        alex, blake = self.couple()
        job = self.job(blake)
        self.hsa(alex, FAMILY, "max")
        blake.add_contribution_plan(ContributionPlan(self.hsa(blake, FAMILY), amount_annual="max", source="payroll"))
        for _ in range(6):
            self.model.step()
        job.retire()
        while not self.model.is_finished:
            self.model.step()
        self.assertEqual(check_model(self.model), [])
        # Six paychecks of a twelfth of 4,000 each; Alex takes the rest in the months left.
        self.assertEqual([self.paid_in(person, 2026) for person in (alex, blake)], [6000, 2000])
        self.assertEqual([self.paid_in(person, 2027) for person in (alex, blake)], [8000, 0])

    def test_a_job_that_ends_within_the_year_leaves_the_rest(self):
        alex, blake = self.couple()
        self.job(blake, end="2027-06")
        self.hsa(alex, FAMILY, "max")
        blake.add_contribution_plan(ContributionPlan(self.hsa(blake, FAMILY), amount_annual="max", source="payroll"))
        self.assertEqual(self.paid(alex, blake), [6000, 2000])

    def test_a_payroll_plan_into_a_second_hsa_is_never_paid(self):
        alex, blake = self.couple()
        self.job(blake)
        self.hsa(alex, FAMILY, "max")
        self.hsa(blake, FAMILY)
        second = self.hsa(blake, FAMILY)
        blake.add_contribution_plan(ContributionPlan(second, amount_annual="max", source="payroll"))
        self.assertEqual(self.paid(alex, blake), [8000, 0])

    def test_a_plan_counts_up_to_its_accounts_override(self):
        alex, blake = self.couple()
        self.hsa(alex, FAMILY, "max")
        self.hsa(blake, FAMILY, "max", contribution_limit_annual=1000)
        self.assertEqual(self.paid(alex, blake), [7000, 1000])

    def test_a_plan_the_bank_cannot_pay_keeps_nothing_after_its_first_month(self):
        for sweep in (False, True):
            with self.subTest(sweep=sweep):
                self.setUp()
                alex, blake = self.couple()
                blake.bank_accounts[0].balance = 0
                self.hsa(alex, FAMILY, "max")
                hsa = self.hsa(blake, FAMILY, None if sweep else "max")
                if sweep:
                    blake.savings_policy = SavingsPolicy(cash_floor=0, sweep_to=hsa)
                self.assertEqual(self.paid(alex, blake), [8000, 0])

    def test_a_plan_the_bank_pays_in_part_keeps_what_it_pays(self):
        # Blake has cash for 1,000 of the 4,000 swept in January.
        alex, blake = self.couple()
        blake.bank_accounts[0].balance = 1000
        self.hsa(alex, FAMILY, "max")
        blake.savings_policy = SavingsPolicy(cash_floor=0, sweep_to=self.hsa(blake, FAMILY))
        self.assertEqual(self.paid(alex, blake, year=2026), [7000, 1000])

    def test_a_month_short_of_cash_leaves_the_other_half(self):
        # Blake never has cash. Alex has less than the plan wants in January, or nothing for a month or two, then plenty.
        for cash, month in ((300, 2), (0, 2), (0, 3)):
            with self.subTest(cash=cash, month=month):
                self.setUp()
                alex, blake = self.couple()
                alex.bank_accounts[0].balance, blake.bank_accounts[0].balance = cash, 0
                for person in (alex, blake):
                    self.hsa(person, FAMILY, "max")
                while not self.model.is_finished:
                    if (self.model.year, self.model.month) == (2026, month):
                        alex.receive_cash(50_000, "gift")
                    self.model.step()
                self.assertEqual(check_model(self.model), [])
                self.assertEqual([self.paid_in(person, 2026) for person in (alex, blake)], [8000, 0])

    def test_the_order_does_not_matter_when_cash_comes_late(self):
        # Both plans end in June. Alex plans 1,000 and has no cash until then, so Blake's plan has the whole 8,000.
        found = []
        for order in ((0, 1), (1, 0)):
            self.setUp()
            couple = [None, None]
            for index in order:
                couple[index] = self.person(("Alex", "Blake")[index])
            alex, blake = couple
            alex.get_married(blake)
            alex.bank_accounts[0].balance = 0
            for index in order:
                plan = ContributionPlan(self.hsa(couple[index], FAMILY), amount_annual=(1000, "max")[index], months=6)
                couple[index].add_contribution_plan(plan)
            for month in range(1, 13):
                if month == 6:
                    alex.receive_cash(50_000, "gift")
                self.model.step()
            self.assertEqual(check_model(self.model), [])
            found.append([self.paid_in(person, 2026) for person in couple])
        self.assertEqual(found[0], found[1])
        self.assertAlmostEqual(sum(found[0]), 8000)

    def test_the_order_does_not_matter_when_the_bank_cannot_pay(self):
        # 100 a month against the 333 that Blake's plan needs, with a gift in October. Until December the plan goes on at
        # that pace; then Blake's bank can pay all that Alex has not used, which is within Blake's half.
        found = []
        for order in ((0, 1), (1, 0)):
            self.setUp()
            couple = self.couple()
            couple[1].bank_accounts[0].balance = 0
            for index in order:
                self.hsa(couple[index], FAMILY, "max")
            for month in range(1, 13):
                couple[1].receive_cash(2000 if month == 10 else 100, "gift")
                self.model.step()
            self.assertEqual(check_model(self.model), [])
            found.append([self.paid_in(person, 2026) for person in couple])
        self.assertEqual(found[0], found[1])
        self.assertAlmostEqual(found[0][1], 11 * 100 + 687.88, places=2)
        self.assertAlmostEqual(sum(found[0]), 8000, places=2)


class TestASurvivor(_Household):
    """An HSA states the coverage of the person it was opened for. A spouse who inherits it has it as their own (IRC
    §223(f)(8)(A)), under their own coverage and limit."""

    end_year = 2028

    def widowed(self, coverage=SELF, **kwargs):
        """Alex, with family coverage, dies in June 2026; Blake's HSA states ``coverage``."""
        alex, blake = self.couple()
        first = self.hsa(alex, FAMILY, "max")
        own = self.hsa(blake, coverage, "max", **kwargs)
        self.dies(alex, 6)
        return alex, blake, first, own

    def test_the_survivor_has_their_own_coverages_limit(self):
        alex, blake, _, _ = self.widowed()
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        # Until June 6/12 of 8,000 is for the two, of which Alex has used 5/12 of 4,000; then 6/12 of 4,000.
        self.assertAlmostEqual(self.paid_in(alex, 2026), 5 / 12 * 4000, places=2)
        self.assertAlmostEqual(self.paid_in(blake, 2026), 4000 - 5 / 12 * 4000 + 2000, places=2)
        self.assertEqual([self.paid_in(blake, year) for year in (2027, 2028)], [4000, 4000])

    def test_without_coverage_the_survivor_contributes_nothing(self):
        _, blake, _, _ = self.widowed(hdhp_start=(2028, 1))
        self.model.run()
        self.assertEqual(check_model(self.model), [])
        self.assertEqual([self.paid_in(blake, year) for year in (2026, 2027, 2028)], [0, 0, 4000])

    def test_the_inherited_hsa_takes_the_survivors_contributions(self):
        _, blake, inherited, own = self.widowed()
        while (self.model.year, self.model.month) < (2027, 1):
            self.model.step()
        self.assertIs(inherited.person, blake)
        before = inherited.balance, own.balance
        blake.remove_contribution_plan(blake.contribution_plans[0])
        blake.add_contribution_plan(ContributionPlan(inherited, amount_annual="max", source="bank"))
        while self.model.year < 2028:
            self.model.step()
        self.assertEqual(check_model(self.model), [])
        self.assertAlmostEqual(inherited.balance - before[0], 4000, places=2)
        self.assertEqual(own.balance, before[1])

    def test_the_late_spouses_override_and_employer_end_with_them(self):
        alex, blake = self.couple()
        first = self.hsa(alex, FAMILY, contribution_limit_annual=9000, employer_contribution_annual=1200)
        self.hsa(blake, SELF)
        self.dies(alex, 6)
        self.model.run()
        self.assertEqual((self.paid_in(alex, 2026), self.paid_in(blake, 2027)), (1200, 0))
        self.assertIs(first.person, blake)
        self.assertEqual(first.annual_contribution_limit(), 4000)

    def test_the_checker_holds_the_survivor_to_their_own_coverage(self):
        self.model.checks = "off"
        _, blake, _, _ = self.widowed(contribution_limit_annual=8000)
        self.model.run()
        found = self.violations()
        self.assertEqual([v for v in found if v[0] > 2026], [(y, blake.unique_id, 4000) for y in (2027, 2028)])

    def test_a_saved_household_keeps_the_inherited_hsa_out_of_the_coverage(self):
        _, blake, inherited, own = self.widowed()
        while (self.model.year, self.model.month) < (2026, 9):
            self.model.step()
        saved = spec_from_model(self.model).person(blake_id(self.model, blake)).accounts
        inherited_there, own_there = sorted((a for a in saved if a.kind == "hsa"), key=lambda a: -a.balance)
        if own.balance > inherited.balance:
            inherited_there, own_there = own_there, inherited_there
        self.assertAlmostEqual(inherited_there.balance, inherited.balance, places=2)
        self.assertEqual((inherited_there.coverage, inherited_there.hdhp_end), ("individual", "2025-12"))
        self.assertEqual((own_there.coverage, own_there.hdhp_end), ("individual", None))


def blake_id(model, person):
    """The id ``person`` has in the spec of ``model``."""
    return next(p.id for p in spec_from_model(model).people if p.name == person.name)


class TestTheCheckAroundAWeddingAndADeath(_Household):
    """``contribution_limits`` goes by who was married in each month, and by what a plan could know of the year."""

    end_year = 2028

    def weds(self, couple, year, month):
        LifeEvents(self.model, [LifeEvent(year, "wedding", couple[0].get_married, couple[1], month=month)])

    def test_two_single_people_each_have_a_limit_before_the_wedding(self):
        alex, blake = self.person("Alex"), self.person("Blake")
        for person in (alex, blake):
            self.hsa(person, FAMILY, "max")
        self.weds((alex, blake), 2027, 2)
        self.model.run()
        self.assertEqual(self.violations(), [])
        self.assertEqual([self.paid_in(person, 2026) for person in (alex, blake)], [8000, 8000])

    def test_an_excess_before_the_wedding_is_each_ones_own(self):
        self.model.checks = "off"
        alex, blake = self.person("Alex"), self.person("Blake")
        self.hsa(alex, FAMILY, "max", contribution_limit_annual=8500)
        self.hsa(blake, FAMILY, "max")
        self.weds((alex, blake), 2027, 2)
        self.model.run()
        self.assertIn((2026, alex.unique_id, 500), self.violations())
        self.assertEqual([person for year, person, _ in self.violations() if year == 2026], [alex.unique_id])

    def test_a_check_after_the_run_knows_a_marriage_that_a_death_has_ended(self):
        # In 2026 Blake, with self-only coverage, has the couple's whole family limit.
        alex, blake = self.couple()
        self.hsa(alex, FAMILY)
        self.hsa(blake, SELF, "max")
        self.dies(alex, 3, 2027)
        self.model.run()
        self.assertEqual(self.paid_in(blake, 2026), 8000)
        self.assertEqual(self.violations(), [])

    def front_loaded(self, person, account, amount="max"):
        person.add_contribution_plan(ContributionPlan(account, amount_annual=amount, source="bank", months=3))

    def test_what_a_death_leaves_over_is_no_violation(self):
        # Alex plans on six shared months from July, in all 6/12 of 4,000 and 6/12 of 8,000, and dies in April.
        alex, blake = self.couple()
        self.front_loaded(alex, self.hsa(alex, SELF))
        self.hsa(blake, FAMILY, hdhp_start=(2026, 7))
        self.dies(alex, 4)
        self.model.run()
        self.assertEqual(self.paid_in(alex, 2026), 6000)
        self.assertEqual(self.violations(), [])

    def test_nor_for_the_survivor(self):
        # Blake has the couple's 8,000 in by March, and from April self-only coverage alone.
        alex, blake = self.couple()
        self.hsa(alex, FAMILY)
        self.front_loaded(blake, self.hsa(blake, SELF))
        self.dies(alex, 4)
        self.model.run()
        self.assertEqual(self.paid_in(blake, 2026), 8000)
        self.assertEqual(self.violations(), [])

    def test_a_wedding_leaves_over_no_violation(self):
        alex, blake = self.person("Alex"), self.person("Blake")
        for person in (alex, blake):
            self.front_loaded(person, self.hsa(person, FAMILY))
        self.weds((alex, blake), 2026, 6)
        self.model.run()
        self.assertEqual([self.paid_in(person, 2026) for person in (alex, blake)], [8000, 8000])
        self.assertEqual(self.violations(), [])

    def test_an_excess_before_a_death_is_reported(self):
        self.model.checks = "off"
        alex, blake = self.couple()
        self.front_loaded(alex, self.hsa(alex, SELF, contribution_limit_annual=7000))
        self.hsa(blake, FAMILY, hdhp_start=(2026, 7))
        self.dies(alex, 4)
        self.model.run()
        self.assertIn((2026, alex.unique_id, 1000), self.violations())

    def test_an_excess_after_a_death_is_reported(self):
        # Blake's 8,000 go in evenly: 6/12 of 8,000 and 6/12 of 4,000 may.
        self.model.checks = "off"
        alex, blake = self.couple()
        self.hsa(alex, FAMILY)
        self.hsa(blake, SELF, "max", contribution_limit_annual=8000)
        self.dies(alex, 6)
        self.model.run()
        self.assertIn((2026, blake.unique_id, 2000), self.violations())

    def test_all_the_hsas_of_someone_who_died_count(self):
        # Alex's coverage has moved to a second HSA in February; the plan still pays the first.
        alex, blake = self.couple()
        first = self.hsa(alex, FAMILY, "max", hdhp_end=(2026, 1))
        self.hsa(alex, FAMILY, hdhp_start=(2026, 2))
        self.hsa(blake, SELF)
        self.dies(alex, 6)
        self.model.run()
        self.assertAlmostEqual(first.balance, 5 / 12 * 8000, places=2)
        self.assertEqual(self.violations(), [])

    def test_and_their_excess_is_still_reported(self):
        self.model.checks = "off"
        alex, _ = self.couple()
        self.hsa(alex, SELF, "max", contribution_limit_annual=9600, hdhp_end=(2026, 1))
        self.hsa(alex, SELF, hdhp_start=(2026, 2))
        self.dies(alex, 7)
        self.model.run()
        self.assertEqual(self.violations(), [(2026, alex.unique_id, 800)])  # 6/12 of 9,600, limit 4,000


if __name__ == "__main__":
    unittest.main()
