# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year-end IRA deduction and Roth contribution phase-outs read a MAGI that includes the taxable part of the
year's Social Security benefits, figured in the worksheets' order (Pub. 590-A, Appendix B).

* The traditional IRA deduction's MAGI (Pub. 590-A Worksheet 1-1) is AGI figured without the IRA deduction, with
  the taxable benefits of Appendix B Worksheet 1: provisional income before the IRA deduction.
* The return's taxable benefits are then figured with the allowed deduction (Appendix B Worksheet 3), and the Roth
  MAGI (Pub. 590-A Worksheet 2-1) is that AGI plus the traditional IRA deduction.

No contribution plan runs, so no tax is computed before the year end: the benefits' taxable share is not on the
ledger when the phase-outs run, and the phase-outs must figure it themselves. Dollar amounts read the published
2024 year of the packaged ``tax_years`` table: a covered single filer's traditional range is 77,000-87,000, the Roth
range 146,000-161,000, the IRA limit 7,000 plus the 1,000 catch-up from 50.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..invariants import check_model
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary


def _worker(salary: float, benefits: float, *, covered: bool = True):
    """A single 63-year-old in 2024 with ``salary`` of wages (an active 401(k) participant when ``covered``) and
    ``benefits`` of Social Security received during the year."""
    model = LifeModel(start_year=2024, end_year=2024)
    person = Person(Family(model), "Alex", age=63, retirement_age=70, spending=Spending(model, 0))
    BankAccount(person, company="Bank", balance=1_000_000, interest_pct=0)
    job = Job(person, company="Example Analytics", role="Analyst", salary=Salary(model, base_annual=salary))
    if covered:
        Job401kAccount(job, after_tax_contrib_pct=1)
    person.income.add_social_security(benefits, currency="USD", source_country="US")
    return model, person


class TestTraditionalIRAPhaseOutMagi(unittest.TestCase):
    def test_taxable_benefits_put_magi_in_the_range(self):
        # Worksheet 1: provisional income 65,000 + 10,000 = 75,000, so 85% of the 20,000 benefits (17,000) is taxable;
        # MAGI 65,000 + 17,000 = 82,000: (87,000 - 82,000) / 10,000 x 8,000 = 4,000 deductible.
        model, person = _worker(65000, 20000)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        ira.contribute(8000)
        model.step_year()
        r = model.tax_returns[2024]
        self.assertAlmostEqual(r.adjustments["ira_deduction"], 4000)
        self.assertAlmostEqual(ira.nondeductible_basis, 4000)
        self.assertAlmostEqual(r.social_security_taxable, 17000)
        self.assertAlmostEqual(r.agi, 65000 - 4000 + 17000)
        self.assertEqual(check_model(model), [])

    def test_worksheet_order_when_the_benefits_are_not_capped(self):
        # Worksheet 1: provisional 45,000 + 25,000 = 70,000; taxable 0.85 x 36,000 + 4,500 = 35,100 (below the
        # 42,500 cap); MAGI 80,100: (87,000 - 80,100) / 10,000 x 8,000 = 5,520 deductible. Worksheet 3 (the return):
        # provisional 39,480 + 25,000 = 64,480; taxable 0.85 x 30,480 + 4,500 = 30,408; AGI 39,480 + 30,408.
        model, person = _worker(45000, 50000)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        ira.contribute(8000)
        model.step_year()
        r = model.tax_returns[2024]
        self.assertAlmostEqual(r.adjustments["ira_deduction"], 5520)
        self.assertAlmostEqual(r.social_security_taxable, 30408)
        self.assertAlmostEqual(r.agi, 69888)

    def test_without_benefits_nothing_changes(self):
        # MAGI 82,000 from wages alone: the same 4,000 as the existing phase-out test's arithmetic.
        model, person = _worker(82000, 0)
        ira = TraditionalIRA(person, balance=0, growth_pct=0)
        ira.contribute(8000)
        model.step_year()
        self.assertAlmostEqual(model.tax_returns[2024].adjustments["ira_deduction"], 4000)


class TestRothPhaseOutMagi(unittest.TestCase):
    def test_taxable_benefits_count_toward_the_roth_limit(self):
        # MAGI 140,000 + 17,000 = 157,000: (161,000 - 157,000) / 15,000 x 8,000 = 2,133.33, rounded up to 2,140
        # allowed; the other 5,860 is returned.
        model, person = _worker(140000, 20000, covered=False)
        roth = RothIRA(person, balance=0, growth_pct=0)
        roth.contribute(8000)
        model.step_year()
        self.assertAlmostEqual(roth.balance, 2140)
        self.assertEqual(check_model(model), [])


if __name__ == "__main__":
    unittest.main()
