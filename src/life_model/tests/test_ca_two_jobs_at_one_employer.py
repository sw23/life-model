# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""CPP, EI and income tax on the pay of two positions at one employer.

The maximums are for each employer (Guide T4001, chapter 2: "applies to each job the employee holds with different employers
(different business numbers)"), and so is the basic exemption, which an employer gives once for a pay period (T4127, chapter
6: 3,500 / P, and none for a payment beside the period's pay). Income tax is figured on the "gross remuneration for the pay
period" (T4127, chapter 4, factor I). So the two paycheques of a month are one month's pay.

The 2026 amounts: the maximum contributory earnings are 74,600 - 3,500 = 71,100 at 5.95% (4,230.45), CPP2 is 4% from 74,600 to
85,000, EI 1.63% to 68,900, and the month's exemption is 291.67.
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.payroll import PaidEarlier, contributions_on
from .test_ca_more_than_one_payer import NO_CLAIM_ON_24000
from .test_ca_payroll import employee, model_checks

LAW = CAConfigModel.load_defaults().for_year(2026).this_year.payroll


def two(first: float, second: float, company: str = "Example Analytics", **changes) -> dict:
    spec = employee(
        jobs=[
            {"id": "first", "company": "Example Analytics", "salary_annual": first},
            {"id": "second", "company": company, "salary_annual": second},
        ]
    )
    return {**spec, **changes}


def paid(spec: dict, months: int = 12):
    """The model and Pat's payments of 2026 after ``months`` of a strict run."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    for _ in range(months):
        model.step()
    return model, model.household.people["pat"].profile("CA").payments[2026]


class TestTwoJobsAtOneEmployer(unittest.TestCase):
    def test_the_two_paycheques_share_the_months_exemption(self):
        # 2,000 and 1,000: (3,000 - 291.67) x 5.95%, the same as one job of 36,000.
        _, payments = paid(two(24000, 12000), months=1)
        self.assertAlmostEqual(payments.contributions["cpp"], (3000 - 3500 / 12) * 0.0595, places=6)

    def test_a_paycheque_under_the_exemption_leaves_the_rest_of_it(self):
        # 100 uses 100 of the 291.67, and the second paycheque the rest.
        _, payments = paid(two(1200, 24000), months=1)
        self.assertAlmostEqual(payments.contributions["cpp"], (2100 - 3500 / 12) * 0.0595, places=6)

    def test_the_year_stops_at_one_maximum(self):
        model, payments = paid(two(70000, 70000))
        self.assertAlmostEqual(payments.contributions["cpp"], 4230.45, places=6)
        self.assertAlmostEqual(payments.contributions["cpp2"], 416.00, places=6)
        self.assertAlmostEqual(payments.contributions["ei"], 1123.07, places=6)
        checks = {check.item: check.wages for check in model_checks(model, 2026)}
        self.assertAlmostEqual(checks["cpp"], 71100, places=6)
        lines = model.household.people["pat"].profile("CA").returns[2026].detail.lines
        self.assertLess(lines.get("T1:44800", 0.0) + lines.get("T1:45000", 0.0), 1e-6)
        self.assertAlmostEqual(lines["T1:30800"], 3519.45, places=6)
        self.assertAlmostEqual(lines["T1:22215"], 711 + 416, places=6)

    def test_a_raise_within_the_month_is_figured_again(self):
        # The first job's pay rises to 5,000 in March: (5,000 + 1,000 - 291.67) x 5.95% in that month.
        raised = {"action": "change_job", "person": "pat", "job": "first", "salary_annual": 60000}
        spec = two(24000, 12000, events=[{**raised, "at": {"year": 2026, "month": 3}}])
        _, payments = paid(spec, months=3)
        contributed = 2 * (3000 - 3500 / 12) + 6000 - 3500 / 12
        self.assertAlmostEqual(payments.contributions["cpp"], contributed * 0.0595, places=6)

    def test_two_employers_each_give_the_exemption(self):
        _, payments = paid(two(24000, 12000, "Example Consulting LLC"), months=1)
        self.assertAlmostEqual(payments.contributions["cpp"], (3000 - 2 * 3500 / 12) * 0.0595, places=6)


class TestTheIncomeTax(unittest.TestCase):
    def one(self, salary: float, **changes) -> float:
        """The income tax withheld in the year from one job of ``salary``."""
        spec = employee(jobs=[{"id": "first", "company": "Example Analytics", "salary_annual": salary}])
        return paid({**spec, **changes})[1].withheld

    def test_it_is_the_tax_on_one_job_of_the_same_pay(self):
        for first, second in ((70000, 70000), (24000, 12000), (1200, 60000), (150000, 30000)):
            with self.subTest(first=first, second=second):
                _, payments = paid(two(first, second))
                self.assertAlmostEqual(payments.withheld, self.one(first + second), places=4)

    def test_the_year_is_close_to_paid(self):
        model, _ = paid(two(70000, 70000))
        result = model.household.people["pat"].profile("CA").returns[2026]
        self.assertLess(abs(result.balance_due), 200)

    def test_a_raise_within_the_month(self):
        def raised(salary: float) -> dict:
            change = {"action": "change_job", "person": "pat", "job": "first", "salary_annual": salary}
            return {"events": [{**change, "at": {"year": 2026, "month": 3}}]}

        _, payments = paid(two(24000, 12000, **raised(60000)))
        self.assertAlmostEqual(payments.withheld, self.one(36000, **raised(72000)), places=4)

    def test_two_employers_each_withhold_on_their_own_pay(self):
        # The second without the personal amounts (Form TD1).
        _, payments = paid(two(60000, 24000, "Example Consulting LLC"))
        self.assertAlmostEqual(payments.withheld, self.one(60000) + NO_CLAIM_ON_24000, places=2)


class TestTheArithmetic(unittest.TestCase):
    def test_the_rest_of_the_exemption(self):
        for month_wages, exemption in ((0, 3500 / 12), (100, 3500 / 12 - 100), (291.67, 0), (5000, 0)):
            with self.subTest(month_wages=month_wages):
                found = contributions_on(1000, PaidEarlier(month_wages, 0, month_wages=month_wages), LAW)
                self.assertAlmostEqual(found.cpp_wages, 1000 - exemption, places=6)


if __name__ == "__main__":
    unittest.main()
