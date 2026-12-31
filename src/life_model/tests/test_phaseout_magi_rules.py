# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""MAGI rules of the year-end phase-outs, on the published 2024 year of the packaged ``tax_years`` table.

* The Roth contribution limit's MAGI leaves out the income of a Roth conversion (IRC §408A(c)(3)(B)(i); Pub. 590-A
  Worksheet 2-1, line 2), while the traditional IRA deduction's keeps it.
* The student loan interest deduction's MAGI is the AGI before that deduction, with the taxable Social Security of the
  return (Form 1040 instructions, Student Loan Interest Deduction Worksheet; the Social Security worksheet leaves the
  deduction out, so there is no circularity), plus any excluded foreign earned income (§221(b)(2)(C)).
* The taxable share of the benefits does not depend on that deduction (§86(b)(2)(A)).
* Every one of these MAGIs has the year's capital losses netted, with at most $3,000 deducted (§1211(b); Form 1040
  line 7), and the losses carried from earlier years.

No contribution plan runs, so no tax is figured before the year end and nothing the phase-outs read is left on the
ledger by an earlier computation.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.policies import convert_to_roth
from ..countries.us.profile import us_profile
from ..debt.student_loan import StudentLoan, StudentLoanType
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax.income import IncomeType
from ..work.job import Job, Salary


def _earner(salary: float, age: int = 40):
    model = LifeModel(start_year=2024, end_year=2024)
    person = Person(Family(model), "Alex", age, 70, Spending(model, 0))
    BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0)
    Job(person, company="Example Analytics", role="Analyst", salary=Salary(model, base_annual=salary))
    return model, person


class TestRothMagiLeavesOutConversions(unittest.TestCase):
    def test_a_conversion_does_not_shrink_the_roth_limit(self):
        # Wages 140,000 and a 20,000 conversion: AGI 160,000 (over the 146,000-161,000 range's middle), Roth MAGI
        # 140,000, under the range: the whole 7,000 stays.
        model, alex = _earner(140000)
        TraditionalIRA(alex, balance=20000, growth_pct=0)
        roth = RothIRA(alex, balance=0, growth_pct=0)
        roth.contribute(7000)
        model.step()
        self.assertEqual(convert_to_roth(alex, 20000), 20000)
        while not model.is_finished:
            model.step()
        self.assertAlmostEqual(model.tax_returns[2024].agi, 160000)
        self.assertAlmostEqual(roth.contribution_basis, 7000)
        self.assertAlmostEqual(roth.balance, 27000)

    def test_income_over_the_range_still_returns_the_contribution(self):
        # Wages 155,000 without a conversion: (161,000 - 155,000) / 15,000 x 7,000 = 2,800 allowed.
        model, alex = _earner(155000)
        roth = RothIRA(alex, balance=0, growth_pct=0)
        roth.contribute(7000)
        model.step_year()
        self.assertAlmostEqual(roth.balance, 2800)


class TestStudentLoanMagi(unittest.TestCase):
    def _loan(self, person):
        return StudentLoan(
            person,
            loan_type=StudentLoanType.FEDERAL_UNSUBSIDIZED,
            original_amount=60000,
            rate_pct=7.0,
            term_years=10,
            school_name="State University",
        )

    def test_taxable_benefits_count(self):
        # Wages 70,000 and 20,000 of benefits: 85% taxable (17,000), MAGI 87,000 in the 80,000-95,000 range:
        # 1 - (95,000 - 87,000) / 15,000 = 0.467 (to three places) of the 2,500 cap is lost, 1,332.50 is deducted.
        model, alex = _earner(70000, age=63)
        self._loan(alex)
        alex.income.add_social_security(20000, currency="USD", source_country="US")
        model.step_year()
        r = model.tax_returns[2024]
        self.assertAlmostEqual(r.social_security_taxable, 17000)
        self.assertAlmostEqual(r.adjustments["student_loan_interest"], 1332.50)

    def test_without_benefits_nothing_changes(self):
        model, alex = _earner(70000, age=63)
        self._loan(alex)
        model.step_year()
        self.assertAlmostEqual(model.tax_returns[2024].adjustments["student_loan_interest"], 2500)

    def test_the_deduction_does_not_lower_the_taxable_benefits(self):
        # Pub. 915 worksheet 1 (single): 24,000 + 14,880 = 38,880; 85% x (38,880 - 34,000) + 4,500 = 8,648.
        model, alex = _earner(0, age=70)
        self._loan(alex)
        alex.income.add(IncomeType.PENSION, 24000)
        alex.income.add_social_security(29760, currency="USD", source_country="US")
        model.step_year()
        r = model.tax_returns[2024]
        self.assertAlmostEqual(r.adjustments["student_loan_interest"], 2500)
        self.assertAlmostEqual(r.social_security_taxable, 8648)
        self.assertAlmostEqual(r.agi, 24000 + 8648 - 2500)


class TestCapitalLossesInTheMagi(unittest.TestCase):
    """2024, single: ranges of 80,000-95,000 (student loan), 77,000-87,000 (IRA, covered) and 146,000-161,000 (Roth)."""

    _loan = TestStudentLoanMagi._loan

    def _loss(self, person, amount):
        person.income.add(IncomeType.LONG_TERM_CAPITAL_GAIN, -amount)

    def test_the_student_loan_magi_has_3000_of_a_larger_loss(self):
        # 88,000 - 3,000 = 85,000: 5,000 / 15,000 = 0.333 of 2,500 is lost.
        model, alex = _earner(88000)
        self._loan(alex)
        self._loss(alex, 30000)
        model.step_year()
        r = model.tax_returns[2024]
        self.assertAlmostEqual(r.adjustments["student_loan_interest"], 1667.50)
        self.assertAlmostEqual(r.agi, 85000 - 1667.50)
        self.assertAlmostEqual(alex.capital_loss_carryforward, 27000)  # used and carried once

    def test_a_carried_loss_counts(self):
        # The same 85,000: 3,000 of the carried loss, then a gain that a carried loss absorbs.
        for wages, gain, left in ((88000, 0, 27000), (85000, 30000, 0)):
            with self.subTest(gain=gain):
                model, alex = _earner(wages)
                self._loan(alex)
                self._loss(alex, -gain)
                alex.capital_loss_carryforward = 30000
                model.step_year()
                self.assertAlmostEqual(model.tax_returns[2024].adjustments["student_loan_interest"], 1667.50)
                self.assertAlmostEqual(alex.capital_loss_carryforward, left)

    def test_the_ira_deduction(self):
        # 85,000 - 3,000 = 82,000: (87,000 - 82,000) / 10,000 x 7,000 = 3,500 deductible.
        model, alex = _earner(85000)
        Job401kAccount(alex.jobs[0], after_tax_contrib_pct=1)
        ira = TraditionalIRA(alex, balance=0, growth_pct=0)
        ira.contribute(7000)
        self._loss(alex, 30000)
        model.step_year()
        self.assertAlmostEqual(model.tax_returns[2024].adjustments["ira_deduction"], 3500)
        self.assertAlmostEqual(ira.nondeductible_basis, 3500)

    def test_the_roth_limit(self):
        # 158,000 - 3,000 = 155,000: (161,000 - 155,000) / 15,000 x 7,000 = 2,800 stays.
        model, alex = _earner(158000)
        roth = RothIRA(alex, balance=0, growth_pct=0)
        roth.contribute(7000)
        self._loss(alex, 30000)
        model.step_year()
        self.assertAlmostEqual(roth.balance, 2800)

    def test_a_net_operating_loss_is_limited_on_the_same_income(self):
        # Wages 155,000 and a 60,000 loss: 152,000 of income, whose 80% limit is over the carried 70,000 (it would not be
        # with the whole loss: 80% x (95,000 - 7,000 - 14,600) = 58,720). MAGI 82,000: 3,500 is deductible.
        model, alex = _earner(155000)
        Job401kAccount(alex.jobs[0], after_tax_contrib_pct=1)
        ira = TraditionalIRA(alex, balance=0, growth_pct=0)
        ira.contribute(7000)
        self._loss(alex, 60000)
        us_profile(alex).net_operating_loss_carryforward = 70000
        model.step_year()
        self.assertAlmostEqual(model.tax_returns[2024].adjustments["ira_deduction"], 3500)


if __name__ == "__main__":
    unittest.main()
