# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What ``explain()`` prints of a Canadian return: sums that add up, no negative zero, and no line for nothing."""

import re
import unittest

import yaml

from ..api import build
from .test_ca_contributions_on_the_return import business, job, with_robin
from .test_ca_payroll import employee

EQUATION = re.compile(
    r"- income tax: national (\S+) \+ regional (\S+) \+ other (\S+) − credits (\S+) − foreign tax credit (\S+) = (\S+)"
)
RRIF = {"kind": "rrif", "country": "CA", "id": "rrif", "balance": 500000, "growth_pct": 5}


def amount(text: str) -> float:
    return float(re.sub(r"[^\d.-]", "", text))


def explained(spec: dict, who: str = "pat"):
    """The explanation of 2026 and ``who``'s return in it."""
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    result = model.run()
    return result.explain(2026), result.tax_returns.result(("CA", 2026, people[who].unique_id))


def with_warnings(spec: dict, *names: str) -> dict:
    spec["meta"]["accepted_warnings"] += names
    return spec


class TestTheIncomeTaxLine(unittest.TestCase):
    def cases(self):
        yield "an employee", employee()
        yield "a worker who died", with_robin([job(120000)])
        yield "a business owner", employee(jobs=[business(60000)])
        savings = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 3000000, "interest_pct": 4}
        yield "interest", employee(jobs=[], accounts=[savings])
        yield (
            "a RRIF",
            with_warnings(employee(birth="1950-01", age=76, jobs=[], accounts=[savings, RRIF]), "fixed_growth"),
        )

    def test_it_adds_up(self):
        for name, spec in self.cases():
            with self.subTest(name):
                text, tax = explained(spec)
                national = tax.detail.federal.tax + tax.detail.provincial.tax
                self.assertGreater(tax.credits_nonrefundable_used, 0)
                self.assertAlmostEqual(
                    tax.income_tax_national + tax.income_tax_regional - tax.credits_nonrefundable_used, national
                )
                self.assertAlmostEqual(
                    tax.income_tax_national
                    + tax.income_tax_regional
                    + tax.other_taxes
                    - tax.credits_nonrefundable_used
                    - tax.credits_refundable
                    - tax.foreign_tax_credit
                    + tax.payroll_employee,
                    tax.total,
                )
                for *terms, total in (map(amount, found) for found in EQUATION.findall(text)):
                    first, second, other, credits, foreign = terms
                    # Each amount is rounded to a dollar.
                    self.assertAlmostEqual(first + second + other - credits - foreign, total, delta=3)

    def test_an_employee(self):
        """80,000 of pay: the tax on the taxable income, by the brackets, before the credits."""
        # Taxable 80,000 - 711 - 216 = 79,073: 8,193.22 + (79,073 - 58,523) x 20.5% = 12,405.97. Ontario: 2,721.4955 + 25,182 x 9.15%.
        _, tax = explained(employee())
        self.assertAlmostEqual(tax.income_tax_national, 8193.22 + 20550 * 0.205, places=4)
        self.assertAlmostEqual(tax.income_tax_regional, 2721.4955 + 25182 * 0.0915, places=4)


class TestTheDetail(unittest.TestCase):
    def test_an_employee_has_no_payroll_part_and_no_refund_of_nothing(self):
        for salary in (45000, 60000, 70000, 80000, 95000, 120000):
            with self.subTest(salary=salary):
                text, tax = explained(employee(jobs=[job(salary)]))
                self.assertNotIn("; payroll on the return", text)
                self.assertNotIn("T1:44800", tax.detail.lines)
                self.assertNotIn("T1:45000", tax.detail.lines)
                self.assertEqual(tax.payroll_employee, 0)

    def test_no_negative_zero(self):
        for salary in (45000, 60000, 70000, 80000, 95000, 120000):
            with self.subTest(salary=salary):
                text, _ = explained(employee(jobs=[job(salary)]))
                self.assertNotRegex(text, r"-CA\$0(\.00)?\b(?!\.)")

    def test_a_refund_and_a_payable_amount_are_shown(self):
        text, _ = explained(with_robin([job(120000)]))
        self.assertIn("; payroll on the return -CA$1,142.65", text)
        self.assertIn("- T1:44800: CA$1,142.65", text)
        text, _ = explained(employee(jobs=[business(60000)]))
        self.assertIn("; payroll on the return CA$6,723.50", text)


if __name__ == "__main__":
    unittest.main()
