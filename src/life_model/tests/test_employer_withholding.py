# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tax withheld by one employer over a year: the 2022 and 2023 tables.

Expected amounts are worked by hand from IRS Pub. 15-T (Worksheet 1A and the annual percentage method tables) and Pub. 15
sections 7 and 9 of the year; the statute or regulation is named where it settles the case.
"""

import unittest

from ..account.bank import BankAccount
from ..config.financial_config import default_financial_config
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import W4, FlatWithholding, federal_withholding
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Bonus, Job, Salary

JOINT = "married_filing_jointly"


def _view(year):
    config = default_financial_config()
    return config.year_view(config.tax_year(year))


def _person(model, name="Alex"):
    person = Person(Family(model), name, age=40, retirement_age=67, spending=Spending(model, 0), state="TX")
    BankAccount(person, company="Bank", balance=50_000, interest_pct=0)
    return person


def _job(person, salary, *, company="Example Analytics", withholding="w4_default", bonus=0.0, signon=0.0, **kwargs):
    return Job(
        person,
        company=company,
        salary=Salary(person.model, base_annual=salary),
        bonus=Bonus(fixed_annual=bonus, signon=signon) if bonus or signon else None,
        payroll=PayrollDeductions(withholding=withholding),
        **kwargs,
    )


def _run(year, *jobs, first=None, build=None):
    """Run one person's ``jobs`` (keyword dicts of :func:`_job`) from ``first`` (default ``year``) and return the model."""
    model = LifeModel(start_year=first or year, end_year=year, checks="strict")
    person = _person(model)
    made = [_job(person, **job) for job in jobs]
    if build is not None:
        build(person, made)
    model.run()
    return model


def _withheld(year, *jobs, first=None, build=None):
    return _run(year, *jobs, first=first, build=build).tax_returns[year]


class TestTablesOf2022And2023(unittest.TestCase):
    def test_salary(self):
        """Single, $100,000: 100,000 - 8,600 = 91,400 (Worksheet 1A line 1i)."""
        for year, expected in (
            (2022, 4807.50 + 0.22 * (91400 - 46125)),  # 14,768.00
            (2023, 5147.00 + 0.22 * (91400 - 49975)),  # 14,260.50
        ):
            with self.subTest(year=year):
                self.assertAlmostEqual(
                    _withheld(year, {"salary": 100000}).federal_income_tax_withheld, expected, places=2
                )

    def test_other_statuses_and_the_step_2_checkbox(self):
        cases = (
            # 2022 joint, $180,000: 167,100 on the row over 96,550.
            (2022, JOINT, False, 180000, 9615.00 + 0.22 * (167100 - 96550)),
            # 2022 head of household, checkbox, $90,000: on the row over 54,225, with no Step 1g amount.
            (2022, "head_of_household", True, 90000, 6854.00 + 0.24 * (90000 - 54225)),
            # 2023 joint, checkbox, $300,000: on the row over 245,100.
            (2023, JOINT, True, 300000, 52832.00 + 0.35 * (300000 - 245100)),
            # 2023 head of household, $60,000: 51,400 on the row over 27,900.
            (2023, "head_of_household", False, 60000, 1570.00 + 0.12 * (51400 - 27900)),
        )
        for year, status, checkbox, wages, expected in cases:
            with self.subTest(year=year, status=status, checkbox=checkbox):
                monthly = federal_withholding(wages / 12, W4(multiple_jobs=checkbox), status, _view(year))
                self.assertAlmostEqual(monthly * 12, expected, places=6)

    def test_flat_withholding_with_a_bonus(self):
        """10% of the $100,000 salary and the supplemental 22% of a $20,000 bonus."""
        r = _withheld(2022, {"salary": 100000, "bonus": 20000, "withholding": FlatWithholding(pct=10)})
        self.assertAlmostEqual(r.federal_income_tax_withheld, 10000 + 4400, places=2)

    def test_a_year_before_the_table_withholds_by_the_earliest(self):
        r = _withheld(2021, {"salary": 100000})
        self.assertAlmostEqual(r.federal_income_tax_withheld, 14768.00, places=2)
