# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""An heir who takes a job where the person who died worked starts the year's payroll maximums from nothing: they are for each
worker's pay from an employer, and the pay of the one who died is not the heir's.

The U.S. wage base for Social Security (IRC §3121(a)(1)) and the $200,000 over which an employer withholds the Additional
Medicare Tax (§3102(f)(1)) go by what the employer has paid "to the employee". So do Canada's: CRA Guide T4001, chapter 2, has
the employer deduct from an employee until the employee's own contributions reach the year's maximum.
"""

import unittest

from ..account.bank import BankAccount
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import payments_of
from ..jurisdiction import Jurisdiction
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary

COMPANY = "Example Analytics"


def household(country: str, *, decedents_pay: float, heirs_pay: float, dies: bool = True, payroll=None):
    """Pat, 60, works at the company and dies in June 2026, leaving everything to Robin, 30, who starts there in July."""
    model = LifeModel(start_year=2026, end_year=2026, seed=1, checks="strict", default_country=country)
    family = Family(model)
    place = Jurisdiction(country, "TX" if country == "US" else "ON")
    people = [
        Person(family, name, age, 65, Spending(model, base_annual=12000), jurisdiction=place)
        for name, age in (("Pat", 60), ("Robin", 30))
    ]
    for person in people:
        BankAccount(person, company="Community Bank", balance=50000, interest_pct=0)

    def hire(person, pay):
        details = {} if payroll is None else {"payroll": payroll()}
        return Job(person, company=COMPANY, role="Analyst", salary=Salary(model, base_annual=pay), **details)

    pat, robin = people
    hire(pat, decedents_pay)
    events = [LifeEvent(2026, "a new job", hire, robin, heirs_pay, month=7)]
    if dies:
        events.insert(0, LifeEvent(2026, "a death", pat.die, month=6))
    LifeEvents(model, events)
    model.run()
    return pat, robin


class TestAJobWhereADecedentWorked(unittest.TestCase):
    def test_the_us_wage_base_and_the_additional_medicare_tax(self):
        """Robin earns 120,000 from July (240,000 a year, half of it), under the base of 184,500 and the 200,000: Social
        Security is 6.2% of all of it, and no Additional Medicare Tax is withheld. Pat had been paid 150,000."""
        payroll = lambda: PayrollDeductions(withholding="w4_default")
        for dies in (True, False):
            with self.subTest(dies=dies):
                _, robin = household("US", decedents_pay=300000, heirs_pay=240000, dies=dies, payroll=payroll)
                paid = payments_of(robin, 2026)
                self.assertAlmostEqual(paid.social_security_withheld, 120000 * 0.062, places=2)
                self.assertAlmostEqual(paid.additional_medicare_withheld, 0, places=2)

    def test_the_canadian_maximums(self):
        """Robin's pay from July is 42,000: CPP is 5.95% of it less six months of the 3,500 exemption, EI 1.63% of it. Pat had
        reached both maximums (74,600 and 68,900 of 2026) by June."""
        for dies in (True, False):
            with self.subTest(dies=dies):
                _, robin = household("CA", decedents_pay=240000, heirs_pay=84000, dies=dies)
                contributions = robin.profile("CA").payments[2026].contributions
                self.assertAlmostEqual(contributions["cpp"], (42000 - 3500 / 2) * 0.0595, places=2)
                self.assertAlmostEqual(contributions["ei"], 42000 * 0.0163, places=2)
                self.assertAlmostEqual(contributions.get("cpp2", 0), 0, places=2)

    def test_two_jobs_of_one_worker_still_share_the_record(self):
        model = LifeModel(start_year=2026, end_year=2026)
        family = Family(model)
        pat, robin = (Person(family, name, 40, 65, Spending(model, base_annual=0)) for name in ("Pat", "Robin"))
        first, second = (Job(pat, company=COMPANY, salary=Salary(model, base_annual=1000)) for _ in range(2))
        other = Job(robin, company=COMPANY, salary=Salary(model, base_annual=1000))
        self.assertIs(first.employer_pay, second.employer_pay)
        self.assertIsNot(first.employer_pay, other.employer_pay)


if __name__ == "__main__":
    unittest.main()
