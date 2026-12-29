# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Tax withheld by one employer over a year: the 2022 and 2023 tables, the wage base and thresholds of a person's jobs
at one company, and supplemental wages over $1,000,000.

Expected amounts are worked by hand from IRS Pub. 15-T (Worksheet 1A and the annual percentage method tables) and Pub. 15
sections 7 and 9 of the year; the statute or regulation is named where it settles the case.
"""

import unittest
from types import SimpleNamespace

from ..account.bank import BankAccount
from ..config.financial_config import default_financial_config
from ..countries.us.payroll_deductions import PayrollDeductions
from ..countries.us.tax.payments import W4, FlatWithholding, federal_withholding
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.employer_pay import EmployerPay, EmployerPayment
from ..work.job import Bonus, Job, Salary
from ..work.pay import BusinessProfit
from ..work.stock import StockPlan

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


def _true_ups(model):
    frame = model.ledger.to_frame()
    return frame[frame.cause.str.contains("true-up", na=False)]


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


class TestSupplementalWagesOverAMillion(unittest.TestCase):
    """26 CFR 31.3402(g)-1(a)(2): 37% on the part of a payment that, added to those *previously* made, is over
    $1,000,000."""

    def setUp(self):
        self.salary = _withheld(2026, {"salary": 100000}).federal_income_tax_withheld

    def _on_bonus(self, bonus):
        model = _run(2026, {"salary": 100000, "bonus": bonus})
        self.assertEqual(len(_true_ups(model)), 0)
        return model.tax_returns[2026].federal_income_tax_withheld - self.salary

    def test_a_bonus_under_the_threshold(self):
        self.assertAlmostEqual(self._on_bonus(800000), 0.22 * 800000, places=2)

    def test_a_bonus_that_crosses_it(self):
        self.assertAlmostEqual(self._on_bonus(1500000), 0.22 * 1000000 + 0.37 * 500000, places=2)

    def test_a_sign_on_bonus_counts_toward_the_later_bonus(self):
        r = _withheld(2026, {"salary": 100000, "signon": 700000, "bonus": 500000})
        self.assertAlmostEqual(r.federal_income_tax_withheld - self.salary, 0.22 * 1000000 + 0.37 * 200000, places=2)

    def test_a_bonus_cut_in_its_month_leaves_the_year_with_what_was_paid(self):
        """The March bonus of $900,000 is cut to $300,000 in March, so a sign-on bonus of $700,000 for a second job there
        in July still fits under $1,000,000."""
        model = LifeModel(start_year=2026, end_year=2026, checks="strict")
        person = _person(model)
        job = _job(person, 100000, bonus=900000, end_year="2026-06")
        _job(person, 100000, signon=700000, start_year="2026-07")

        def cut():
            job.salary.bonus_plan = Bonus(fixed_annual=300000)

        LifeEvents(model, [LifeEvent(2026, "Bonus cut", cut, month=3)])
        model.run()
        self.assertAlmostEqual(
            model.tax_returns[2026].federal_income_tax_withheld - self.salary, 0.22 * 1000000, places=2
        )


class TestOneEmployerSeveralJobs(unittest.TestCase):
    """The wage base (IRC 3121(a)(1)), the $200,000 Additional Medicare Tax threshold (IRC 3102(f)(1)) and the
    $1,000,000 of supplemental wages go by what one employer pays the person in the year."""

    def _check_300000(self, r):
        self.assertAlmostEqual(r.social_security_withheld, 184500 * 0.062, places=2)  # 11,439.00
        self.assertAlmostEqual(r.additional_medicare_tax_withheld, 100000 * 0.009, places=2)  # 900.00
        self.assertAlmostEqual(r.medicare_withheld, 300000 * 0.0145 + 900, places=2)
        self.assertAlmostEqual(r.excess_social_security_withheld, 0.0, places=2)

    def test_one_after_the_other(self):
        self._check_300000(
            _withheld(2026, {"salary": 300000, "end_year": "2026-06"}, {"salary": 300000, "start_year": "2026-07"})
        )

    def test_at_the_same_time(self):
        model = _run(2026, {"salary": 150000}, {"salary": 150000})
        self._check_300000(model.tax_returns[2026])
        self.assertEqual(len(_true_ups(model)), 0)

    def test_a_raise_at_one_of_them_mid_month(self):
        """The first job's raise in January comes out of the base before the second job's January paycheck."""

        def build(person, jobs):
            def raise_pay():
                jobs[0].salary.base = 1200000

            LifeEvents(person.model, [LifeEvent(2026, "Raise", raise_pay, month=1)])

        r = _withheld(2026, {"salary": 600000}, {"salary": 1200000}, build=build)
        self.assertAlmostEqual(r.social_security_withheld, 184500 * 0.062, places=2)
        self.assertAlmostEqual(r.additional_medicare_tax_withheld, (2400000 - 200000) * 0.009, places=2)

    def test_a_job_started_by_an_event(self):
        def build(person, jobs):
            def change():
                jobs[0].retire()
                _job(person, 300000)

            LifeEvents(person.model, [LifeEvent(2026, "New role", change, month=7)])

        # The old job's July paycheck is kept, so the year's pay is thirteen paychecks of $25,000.
        r = _withheld(2026, {"salary": 300000}, build=build)
        self.assertAlmostEqual(r.social_security_withheld, 184500 * 0.062, places=2)
        self.assertAlmostEqual(r.additional_medicare_tax_withheld, (325000 - 200000) * 0.009, places=2)

    def test_supplemental_wages_add_up(self):
        r = _withheld(
            2026,
            {"salary": 100000, "end_year": "2026-06", "bonus": 600000},
            {"salary": 100000, "start_year": "2026-07", "signon": 600000},
        )
        salary = _withheld(2026, {"salary": 100000}).federal_income_tax_withheld
        self.assertAlmostEqual(r.federal_income_tax_withheld - salary, 0.22 * 1000000 + 0.37 * 200000, places=2)

    def test_two_employers_each_have_their_own(self):
        """6.2% up to the base by each; the return credits what is over the base (IRC 6413(c))."""
        r = _withheld(
            2026,
            {"salary": 300000, "company": "First"},
            {"salary": 300000, "company": "Second"},
        )
        self.assertAlmostEqual(r.social_security_withheld, 2 * 184500 * 0.062, places=2)
        self.assertAlmostEqual(r.excess_social_security_withheld, 184500 * 0.062, places=2)
        self.assertAlmostEqual(r.additional_medicare_tax_withheld, 2 * 100000 * 0.009, places=2)

    def test_the_next_year_starts_again(self):
        jobs = ({"salary": 300000, "end_year": "2025-12"}, {"salary": 300000, "start_year": "2026-01"})
        self._check_300000(_withheld(2026, *jobs, first=2025))

    def test_who_is_one_employer(self):
        model = LifeModel(start_year=2026, end_year=2026)
        alex, sam = _person(model), _person(model, "Sam")
        job = _job(alex, 100000)
        self.assertIs(_job(alex, 100000).employer_pay, job.employer_pay)
        for other in (
            _job(alex, 100000, company="Other"),
            _job(sam, 100000),
            _job(alex, 100000, jurisdiction="CA", currency="USD"),
            Job(alex, company=job.company, salary=Salary(model, base_annual=50000), pay=BusinessProfit()),
        ):
            self.assertIsNot(other.employer_pay, job.employer_pay)


class TestEmployerPay(unittest.TestCase):
    def test_what_was_paid_before_a_payment(self):
        model = SimpleNamespace(year=2026, period=3, fx=SimpleNamespace(rate=lambda base, quote: 0.75))
        pay = EmployerPay(model)
        dollars, canadian = SimpleNamespace(currency="USD"), SimpleNamespace(currency="CAD")
        first = pay.add(EmployerPayment(dollars, 3, regular=900, supplemental=100, payroll_wages=1000))
        second = pay.add(EmployerPayment(canadian, 3, regular=2000, payroll_wages=2000))
        self.assertEqual(pay.before(first, currency="USD"), (0, 0))
        self.assertEqual(pay.before(second, currency="USD"), (1000, 100))
        # The second job is paid in another currency: its pay counts at the month's rate.
        self.assertEqual(pay.before(currency="USD"), (1000 + 1500, 100))
        self.assertEqual(pay.this_month(dollars), [first])
        first.payroll_wages = 1200  # trued up: still the first payment
        self.assertEqual(pay.before(second, currency="USD"), (1200, 100))
        model.year = 2027
        self.assertEqual(pay.before(second, currency="USD"), (0, 0))


class TestStockVest(unittest.TestCase):
    """A vest is paid after the month's paycheck, as supplemental wages of the same employer."""

    @staticmethod
    def _vest(value, **options):
        def build(person, jobs):
            StockPlan(jobs[0], signon_value=4 * value, growth_pct=0, **options)

        return build

    def test_the_vest_does_not_change_the_paycheck_before_it(self):
        """$120,000 of salary and a $200,000 vest in January 2026, from one employer: the base and the $200,000
        threshold are each passed once."""
        r = _withheld(2026, {"salary": 120000}, first=2025, build=self._vest(200000))
        self.assertAlmostEqual(r.social_security_withheld, 184500 * 0.062, places=2)
        self.assertAlmostEqual(r.additional_medicare_tax_withheld, (320000 - 200000) * 0.009, places=2)

    def test_the_w4s_monthly_amounts_are_withheld_once_a_month(self):
        """Step 4(c)'s extra amount is for each pay period, and the flat rate disregards the Form W-4
        (26 CFR 31.3402(g)-1(a)(7)(ii))."""
        for withholding in (W4(extra_monthly=100), FlatWithholding(amount_monthly=1500)):
            with self.subTest(withholding=withholding):
                job = {"salary": 120000, "withholding": withholding}
                salary = _withheld(2026, job, first=2025).federal_income_tax_withheld
                r = _withheld(2026, job, first=2025, build=self._vest(10000))
                self.assertAlmostEqual(r.federal_income_tax_withheld - salary, 2200, places=2)
