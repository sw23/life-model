# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The compensation for a U.S. IRA of somebody whom the U.S. does not tax on all of their income, against the stub country
ZY.

The limit is "the compensation includible in the individual's gross income" (IRC §219(b)(1)(B); §408A(c)(2) for a Roth
IRA). A non-resident alien's gross income is only what is from U.S. sources or connected with a U.S. business (§872(a)),
and pay is sourced where the work is done (§861(a)(3), §862(a)(3)). So pay for work abroad lets nothing into an IRA, and
pay for work in the U.S. does."""

import unittest

from ..account.bank import BankAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..jurisdiction import Jurisdiction
from ..policies import ContributionPlan
from ..work.job import Job, Salary
from .stub_countries import register_stub_countries
from .test_us_cross_border import _model, _person, _run


class TestAZYCitizen(unittest.TestCase):
    def setUp(self):
        register_stub_countries(self)

    def contributed(self, *jobs, end: int = 2026, plan=None, **person) -> float:
        """What stays in the U.S. IRA of a ZY citizen, with a plan of $7,000 a year; ``jobs`` are the country each is in and
        its other terms."""
        model = _model(end=end)
        ann = _person(model, "Ann", 40, **{"country": "ZY", "citizenships": ["ZY"], **person})
        BankAccount(ann, company="US Bank", balance=50_000, interest_pct=0.0, jurisdiction="US", currency="USD")
        for country, terms in jobs:
            pay = 480_000 if country == "ZY" else 60_000
            Job(ann, company="Works", salary=Salary(model, base_annual=pay), jurisdiction=country, **terms)
        ira = TraditionalIRA(owner=ann, balance=0, growth_pct=0, jurisdiction="US", currency="USD")
        ann.add_contribution_plan(ContributionPlan(ira, amount_annual=7_000, **(plan or {})))
        _run(self, model)
        return ira.balance

    def test_pay_for_work_abroad(self):
        self.assertEqual(self.contributed(("ZY", {})), 0)

    def test_a_us_job_worked_from_abroad(self):
        self.assertEqual(self.contributed(("US", {"remote_from": ["ZY"]})), 0)

    def test_pay_for_work_in_the_us(self):
        self.assertAlmostEqual(self.contributed(("US", {})), 7_000)

    def test_a_move_to_the_us(self):
        move = {"residency": [("2027-07", Jurisdiction("US", "TX"))]}
        # The ZY job ends in the month of the move, whose pay of 40,000 ZYD ($5,000) a resident alien has. A U.S. job from
        # then on allows the whole of the year's contributions, those of the first months too.
        us_job = ("US", {"start_year": "2027-07"})
        self.assertAlmostEqual(self.contributed(("ZY", {}), end=2027, **move), 5_000)
        january = {"months": 1}
        self.assertAlmostEqual(self.contributed(("ZY", {}), us_job, end=2027, plan=january, **move), 7_000)


if __name__ == "__main__":
    unittest.main()
