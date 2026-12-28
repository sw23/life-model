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
from ..insurance.general_insurance import (
    DisabilityInsurance,
    HealthInsurance,
    Insurance,
    InsuranceType,
    LongTermCareInsurance,
)
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary, SelfEmployment
from ..work.stock import ESPP, StockPlan


def _person(model: LifeModel, age: int = 40, **kwargs) -> Person:
    return Person(Family(model), "Alex", age, 65, Spending(model, base_annual=0), state="TX", **kwargs)


class TestInsurance(unittest.TestCase):
    def setUp(self):
        self.person = _person(LifeModel(start_year=2026, end_year=2027))

    def test_a_kind_with_its_own_terms_is_its_own_class(self):
        for kind, cls in (
            (InsuranceType.HEALTH, HealthInsurance),
            (InsuranceType.DISABILITY, DisabilityInsurance),
            (InsuranceType.LONG_TERM_CARE, LongTermCareInsurance),
        ):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, cls.__name__):
                    Insurance(self.person, kind, "Example Mutual", 100, 1000)
                policy = cls(self.person, "Example Mutual", 100, 1000)
                self.assertIs(policy.insurance_type, kind)
        self.assertEqual(len(self.person.model.registries.general_insurance_policies.get_items(self.person)), 3)

    def test_a_car_policy_has_no_other_kind_s_terms(self):
        policy = Insurance(self.person, InsuranceType.AUTO, "Example Mutual", 100, 1000)
        for name in ("oop_max_annual", "marketplace", "benefit_pct", "disability_claim", "lifetime_benefit_max"):
            self.assertFalse(hasattr(policy, name), name)


class TestWork(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2026)
        self.person = _person(self.model)

    def test_a_business_is_a_job_with_expenses(self):
        business = SelfEmployment(
            self.person, company="Alex Shop", salary=Salary(self.model, base_annual=90_000), expenses_annual=30_000
        )
        self.assertIsInstance(business, Job)
        self.assertEqual((business.kind, business.net_profit()), ("self_employed", 60_000))
        self.assertNotIn("payroll", inspect.signature(SelfEmployment.__init__).parameters)
        job = Job(self.person, company="Example Co", salary=Salary(self.model, base_annual=1))
        self.assertEqual(job.kind, "w2")
        for name in ("expenses_annual", "sep_account", "sstb", "net_profit"):
            self.assertFalse(hasattr(job, name), name)

    def test_a_stock_purchase_plan_is_apart_from_the_grants(self):
        job = Job(self.person, company="Example Co", salary=Salary(self.model, base_annual=1))
        espp = ESPP(job, contribution_pct=5)
        self.assertIs(job.espp, espp)
        self.assertIsNone(job.stock_plan)
        self.assertIs(StockPlan(job).job, job)
        business = SelfEmployment(self.person, company="Alex Shop", salary=Salary(self.model, base_annual=1))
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
        from ..account.traditional_IRA import TraditionalIRA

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
