# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Who is covered by a workplace plan, for the traditional IRA deduction, on the published 2024 year of the packaged
``tax_years`` table.

* A person is an active participant "for any part of" the year (IRC §219(g)(5)); in a defined contribution plan, when
  amounts are contributed or allocated to their account for it (Pub. 590-A, "For Which Year(s) Are You Covered?"). Leaving
  the job does not undo that.
* On a separate return the spouse's coverage counts too, unless the two lived apart all year (§219(g)(1), (4) and (7); Pub.
  590-A Table 1-3: "married filing separately with a spouse who is covered by a plan at work", a partial deduction
  under $10,000 of modified AGI and none from there on). The model's spouses share a household.

2024: 7,000 at most; a covered single person's deduction is phased out from 77,000 to 87,000, and a covered spouse's on a
joint return from 230,000 to 240,000.
"""

import unittest

from ..account.bank import BankAccount
from ..account.pension import Pension
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.profile import us_profile
from ..countries.us.tax.federal import FilingStatus
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit

SEPARATE, JOINT = FilingStatus.MARRIED_FILING_SEPARATELY, FilingStatus.MARRIED_FILING_JOINTLY


class _Case(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2024, end_year=2025, checks="strict")
        self.family = Family(self.model)

    def person(self, name: str, salary: float, *, plan_pct: "float | None" = None, end: "str | None" = None) -> Person:
        """Somebody of 40 with a job, paid until ``end``, and a 401(k) they put ``plan_pct`` percent in."""
        person = Person(self.family, name, 40, 70, Spending(self.model, 0))
        BankAccount(person, company="Bank", balance=100_000, interest_pct=0)
        if salary:
            pay = Salary(self.model, base_annual=salary, raise_pct=0)
            job = Job(person, company=f"{name}'s employer", role="Analyst", salary=pay, end_year=end)
            if plan_pct is not None:
                Job401kAccount(job, pretax_contrib_pct=plan_pct)
        return person

    def deducted(self, person: Person, year: int = 2024) -> float:
        """What ``person`` deducts of 7,000 paid into a traditional IRA in ``year``; the rest is basis."""
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        while self.model.year < year:
            self.model.step_year()
        self.assertEqual(ira.contribute(7_000), 7_000)
        self.model.step_year()
        (filed,) = [r for r in self.model.tax_returns.for_year(year) if person.name in r.member_names]
        self.filed = filed
        deducted = filed.adjustments.get("ira_deduction", 0.0)
        self.assertAlmostEqual(ira.nondeductible_basis, 7_000 - deducted)
        return deducted


class TestAJobLeftInTheYear(_Case):
    def test_covered_for_the_part_of_the_year_worked(self):
        # Six months of 200,000 less 10% deferred: 90,000 of modified AGI, over 87,000.
        self.assertEqual(self.deducted(self.person("Alex", 200_000, plan_pct=10, end="2024-06")), 0)

    def test_a_partial_deduction(self):
        # Six months of 180,000 less 10%: 81,000. (87,000 - 81,000) / 10,000 x 7,000.
        self.assertAlmostEqual(self.deducted(self.person("Alex", 180_000, plan_pct=10, end="2024-06")), 4_200)

    def test_nothing_was_put_in_the_plan(self):
        self.assertEqual(self.deducted(self.person("Alex", 200_000, plan_pct=0, end="2024-06")), 7_000)

    def test_not_covered_the_year_after(self):
        alex = self.person("Alex", 200_000, plan_pct=10, end="2024-12")
        pay = Salary(self.model, base_annual=200_000, raise_pct=0)
        Job(alex, company="A new employer", role="Analyst", salary=pay, start_year="2025-01")
        self.assertEqual(self.deducted(alex, year=2025), 7_000)

    def test_a_job_that_goes_on(self):
        self.assertEqual(self.deducted(self.person("Alex", 100_000, plan_pct=10)), 0)


class TestAPlanOfACurrentJob(_Case):
    """Pub. 590-A, "Defined contribution plan": covered "if amounts are contributed or allocated to your account for the
    plan year". A plan that nobody pays into covers nobody."""

    def plan(self, salary=100_000, **terms) -> Person:
        alex = self.person("Alex", salary)
        Job401kAccount(alex.jobs[0], **{"pretax_contrib_pct": 0, **terms})
        return alex

    def test_nobody_pays_in(self):
        self.assertEqual(self.deducted(self.plan()), 7_000)

    def test_after_tax_money(self):
        self.assertEqual(self.deducted(self.plan(after_tax_contrib_pct=2)), 0)

    def test_roth_money(self):
        self.assertEqual(self.deducted(self.plan(roth_contrib_pct=2)), 0)

    def test_a_joint_return(self):
        # Of 250,000, over the 240,000 of a covered spouse.
        for lees_pct, deducted in ((0, 7_000), (5, 0)):
            with self.subTest(lees_pct=lees_pct):
                self.setUp()
                kim, lee = self.person("Kim", 125_000), self.person("Lee", 125_000, plan_pct=lees_pct)
                kim.get_married(lee)
                self.assertEqual(self.deducted(kim), deducted)


class TestAPension(_Case):
    """Pub. 590-A, "Defined benefit plan": "If you are eligible to participate in your employer's defined benefit plan for
    the plan year that ends within your tax year, you are covered", whether or not anything is vested."""

    def pension(self, person: Person, company: str) -> Pension:
        return Pension(
            person,
            company=company,
            vesting_years=5,
            benefit_multiplier_pct=2,
            years_of_service=3,
            final_salary_annual=100_000,
        )

    def test_a_pension_that_accrues_at_the_job_covers_the_worker(self):
        alex = self.person("Alex", 100_000)
        self.pension(alex, "Alex's employer")
        self.assertEqual(self.deducted(alex), 0)

    def test_also_beside_a_plan_that_nobody_pays_into(self):
        alex = self.person("Alex", 100_000, plan_pct=0)
        self.pension(alex, "Alex's employer")
        self.assertEqual(self.deducted(alex), 0)

    def test_a_pension_of_an_earlier_employer_covers_nobody(self):
        alex = self.person("Alex", 100_000)
        self.pension(alex, "Earlier employer")
        self.assertEqual(self.deducted(alex), 7_000)


class TestABusiness(_Case):
    def deducted_by_owner(self, contribution_pct):
        alex = self.person("Alex", 0)
        pay = Salary(self.model, base_annual=150_000, raise_pct=0)
        sep = TraditionalIRA(alex, balance=0, growth_pct=0)
        plan = {} if contribution_pct is None else {"sep_account": sep, "plan_contribution_percent": contribution_pct}
        Job(alex, company="Self", role="Owner", salary=pay, pay=BusinessProfit(**plan))
        return self.deducted(alex)

    def test_a_sep_with_a_contribution_covers_its_owner(self):
        self.assertEqual(self.deducted_by_owner(10), 0)

    def test_a_sep_without_one_does_not(self):
        self.assertEqual(self.deducted_by_owner(0), 7_000)
        self.setUp()
        self.assertEqual(self.deducted_by_owner(None), 7_000)


class TestTheSpouseOfASeparateFiler(_Case):
    def couple(self, status, plan_pct, end=None, salary=60_000):
        kim, lee = self.person("Kim", salary), self.person("Lee", 120_000, plan_pct=plan_pct, end=end)
        kim.get_married(lee)
        for person in (kim, lee):
            us_profile(person).filing_status = status
        return kim

    def test_the_spouse_is_covered(self):
        self.assertEqual(self.deducted(self.couple(SEPARATE, 5)), 0)
        self.assertEqual((self.filed.filing_status, self.filed.member_names), (SEPARATE.name, ("Kim",)))

    def test_a_low_income_leaves_part_of_it(self):
        # 8,000 of modified AGI: (10,000 - 8,000) x 70% (Pub. 590-A Worksheet 1-2, line 4).
        self.assertAlmostEqual(self.deducted(self.couple(SEPARATE, 5, salary=8_000)), 1_400)

    def test_the_spouse_left_the_job_in_the_year(self):
        self.assertEqual(self.deducted(self.couple(SEPARATE, 5, end="2024-06")), 0)

    def test_the_spouse_is_not_covered(self):
        self.assertEqual(self.deducted(self.couple(SEPARATE, None)), 7_000)

    def test_a_joint_return_has_the_higher_range(self):
        # 60,000 and 114,000 are under 230,000.
        self.assertEqual(self.deducted(self.couple(JOINT, 5)), 7_000)


if __name__ == "__main__":
    unittest.main()
