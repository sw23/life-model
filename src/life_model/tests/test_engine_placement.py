# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Each engine class holds what is true of the thing it models: the terms of one kind of policy or work are on that
kind's class, and what one country counts about a person or a child is on that country's record."""

import inspect
import unittest

from ..charity.donation import Donation, DonationType
from ..countries.us.profile import student_record, us_profile
from ..dependents.child import Child
from ..insurance.coverage import (
    DisabilityCoverage,
    HealthCoverage,
    InsuranceCoverage,
    InsuranceType,
    LongTermCareCoverage,
    coverage_for,
)
from ..insurance.general_insurance import Insurance
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit, Wages
from ..work.stock import ESPP, StockPlan


def _person(model: LifeModel, age: int = 40, **kwargs) -> Person:
    return Person(Family(model), "Alex", age, 65, Spending(model, base_annual=0), state="TX", **kwargs)


class TestInsurance(unittest.TestCase):
    def setUp(self):
        self.person = _person(LifeModel(start_year=2026, end_year=2027))

    def _policy(self, coverage) -> Insurance:
        return Insurance(self.person, coverage, "Example Mutual", 100, 1000)

    def test_a_policy_is_one_class_whatever_it_covers(self):
        for kind, own in (
            (InsuranceType.HEALTH, HealthCoverage),
            (InsuranceType.DISABILITY, DisabilityCoverage),
            (InsuranceType.LONG_TERM_CARE, LongTermCareCoverage),
            (InsuranceType.AUTO, InsuranceCoverage),
        ):
            with self.subTest(kind=kind):
                policy = self._policy(kind)
                self.assertIs(type(policy), Insurance)
                self.assertIs(type(policy.coverage), own)
                self.assertIs(policy.insurance_type, kind)
                self.assertIs(policy.coverage.policy, policy)
        self.assertEqual(len(self.person.model.registries.general_insurance_policies.get_items(self.person)), 4)
        self.assertEqual(Insurance.__subclasses__(), [])

    def test_a_car_policy_has_no_other_kind_s_terms(self):
        policy = self._policy(InsuranceType.AUTO)
        for name in ("oop_max_annual", "marketplace", "benefit_pct", "claim", "lifetime_benefit_max"):
            self.assertFalse(hasattr(policy, name), name)
            self.assertFalse(hasattr(policy.coverage, name), name)
        with self.assertRaises(TypeError):
            coverage_for(InsuranceType.AUTO, benefit_pct=60)
        with self.assertRaisesRegex(ValueError, "HealthCoverage"):
            InsuranceCoverage(InsuranceType.HEALTH)

    def test_a_coverage_belongs_to_one_policy(self):
        coverage = DisabilityCoverage(benefit_pct=60)
        self._policy(coverage)
        with self.assertRaisesRegex(ValueError, "one policy"):
            self._policy(coverage)

    def test_a_new_kind_of_coverage_needs_no_change_to_the_policy(self):
        class MonthlyCoverage(InsuranceCoverage):
            """Premiums a twelfth a month, and claims up to twice the coverage amount."""

            claim_limit = 2000.0

            def charge_premium(self):
                self.policy.stat_premiums_paid += self.policy.annual_premium / 12

        policy = self._policy(MonthlyCoverage(InsuranceType.UMBRELLA))
        self.person.model.step_year()
        self.assertAlmostEqual(policy.stat_premiums_paid, 100)
        self.assertEqual(policy.file_claim(1500, "a loss").payout_amount, 1500)


class TestWork(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026)
        self.person = _person(self.model)

    def _job(self, base: float = 1, **kwargs) -> Job:
        return Job(self.person, company="Example Co", salary=Salary(self.model, base_annual=base), **kwargs)

    def test_a_job_is_one_class_however_it_pays(self):
        business = self._job(90_000, pay=BusinessProfit(expenses_annual=30_000))
        job = self._job()
        self.assertEqual((type(business), type(job)), (Job, Job))
        self.assertEqual(Job.__subclasses__(), [])
        self.assertEqual((business.self_employed, business.role, business.pay.net_profit), (True, "Owner", 60_000))
        self.assertEqual((job.self_employed, job.role, type(job.pay)), (False, "Employee", Wages))
        for name in ("expenses_annual", "sep_account", "sstb", "net_profit"):
            self.assertFalse(hasattr(job, name), name)
            self.assertFalse(hasattr(job.pay, name), name)

    def test_a_pay_arrangement_belongs_to_one_job(self):
        pay = BusinessProfit()
        self._job(pay=pay)
        with self.assertRaisesRegex(ValueError, "one job"):
            self._job(pay=pay)
        self.assertEqual(len(self.person.jobs), 1)

    def test_a_stock_purchase_plan_is_apart_from_the_grants(self):
        job = Job(self.person, company="Example Co", salary=Salary(self.model, base_annual=1))
        espp = ESPP(job, contribution_pct=5)
        self.assertIs(job.espp, espp)
        self.assertIsNone(job.stock_plan)
        self.assertIs(StockPlan(job).job, job)
        business = self._job(pay=BusinessProfit())
        with self.assertRaisesRegex(ValueError, "employee"):
            ESPP(business, contribution_pct=5)


class TestCountryRecords(unittest.TestCase):
    def test_a_person_has_no_us_tallies_of_their_own(self):
        person = _person(LifeModel(start_year=2026, end_year=2026))
        for name in ("hsa_medical_reimbursed", "roth_conversions_ytd", "_elective_deferrals_ytd", "social_security"):
            self.assertNotIn(name, vars(person))
        for name in ("widowed_year", "estimated_payments"):
            self.assertNotIn(name, inspect.signature(Person.__init__).parameters)

    def test_the_year_s_tallies_start_again_each_year(self):
        model = LifeModel(start_year=2026, end_year=2027)
        person = _person(model)
        record = us_profile(person)
        person.record_401k_elective_deferral(5_000)
        person.roth_conversions_ytd = 3_000
        record.hsa_medical_reimbursed = 200
        record.charitable_distributions_ytd = 100
        self.assertEqual((record.elective_deferrals_ytd, record.roth_conversions_ytd), (5_000, 3_000))
        model.step_year()
        self.assertEqual(
            (
                record.elective_deferrals_ytd,
                record.roth_conversions_ytd,
                record.hsa_medical_reimbursed,
                record.charitable_distributions_ytd,
            ),
            (0, 0, 0, 0),
        )

    def test_a_record_kept_aside_is_reset_too(self):
        """A record made before the U.S. connected to the person is not among their profiles."""
        from .stub_countries import register_stub_countries
        from .stub_currency_household import stub_config

        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026, config=stub_config())
        person = Person(Family(model), "Bo", 40, 65, Spending(model, base_annual=0), country="ZZ")
        us_profile(person).roth_conversions_ytd = 10
        self.assertNotIn("US", person.profiles)
        person.on_year_end()
        self.assertEqual(us_profile(person).roth_conversions_ytd, 0)

    def test_the_education_credit_s_years_go_with_the_child(self):
        model = LifeModel(start_year=2026, end_year=2026)
        child = Child(_person(model), "Kit", 2006)
        self.assertEqual(child.country_records, {})
        student_record(child).aotc_years_claimed += 1
        child.person = _person(model)
        self.assertEqual(student_record(child).aotc_years_claimed, 1)


class TestDonation(unittest.TestCase):
    def test_a_gift_straight_from_accounts_is_the_year_s_gift(self):
        """Two accounts share one gift, and the month's own donation then takes nothing from the bank."""
        from ..countries.us.agents.traditional_ira import TraditionalIRA

        model = LifeModel(start_year=2026, end_year=2026)
        person = _person(model, age=75)
        first, second = (TraditionalIRA(person, balance=balance, growth_pct=0) for balance in (400, 5_000))
        donation = Donation(person, "Food Bank", 1_000, DonationType.QCD)
        self.assertEqual(donation.give_from(first, 10_000, cause="gift"), 400)
        self.assertEqual(donation.give_from(second, 10_000, cause="gift"), 600)
        self.assertEqual(donation.give_from(second, 10_000, cause="gift"), 0)
        self.assertEqual(donation.make_donation(), 1_000)
        self.assertEqual((second.balance, donation.stat_total_donated), (4_400, 1_000))


if __name__ == "__main__":
    unittest.main()
