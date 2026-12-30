# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""CPP, CPP2, EI and income tax withholding in Canada, against amounts worked by hand.

The rates are the CRA's (T4127, 124th edition). For 2026: CPP 5.95% of earnings from 3,500 to 74,600 (at most 4,230.45, of
which 3,519.45 is base and 711 the first additional), CPP2 4% from there to 85,000 (416), EI 1.63% to 68,900 (1,123.07).
"""

import itertools
import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.payroll import (
    Contributions,
    PaidEarlier,
    contributions_on,
    lump_sum_tax,
    paycheque_tax,
    pension_tax,
    pensionable_months,
    settle_contributions,
)

CONFIG = CAConfigModel.load_defaults()
LAW = CONFIG.for_year(2026).this_year


def year_of(monthly: float, law=LAW.payroll) -> list:
    """Twelve equal paycheques by one employer."""
    paid = []
    for month in range(12):
        earlier = PaidEarlier(monthly * month, sum(one.cpp_wages for one in paid))
        paid.append(contributions_on(monthly, earlier, law))
    return paid


class TestContributions(unittest.TestCase):
    def test_the_published_maximums(self):
        """Each year's maximum employee contributions, as the CRA prints them."""
        for year, cpp, base, additional, cpp2, ei in (
            (2026, 4230.45, 3519.45, 711.00, 416.00, 1123.07),
            (2027, 4209.00, 3477.00, 732.00, 428.00, 1161.12),
        ):
            paid = year_of(20000, CONFIG.for_year(year).this_year.payroll)
            with self.subTest(year=year):
                self.assertAlmostEqual(sum(one.cpp for one in paid), cpp, places=6)
                self.assertAlmostEqual(sum(one.cpp_base for one in paid), base, places=6)
                self.assertAlmostEqual(sum(one.cpp_additional for one in paid), additional, places=6)
                self.assertAlmostEqual(sum(one.cpp2 for one in paid), cpp2, places=6)
                self.assertAlmostEqual(sum(one.ei for one in paid), ei, places=6)

    def test_a_year_at_80000(self):
        # Each month (6,666.67 - 291.67) x 5.95% = 379.3125; eleven months are 4,172.4375, December the last 58.0125.
        paid = year_of(80000 / 12)
        self.assertAlmostEqual(paid[0].cpp, 379.3125, places=6)
        self.assertAlmostEqual(paid[11].cpp, 58.0125, places=6)
        # CPP2 starts when the year's pay passes 74,600, in December: 5,400 x 4%.
        self.assertEqual([one.cpp2 for one in paid[:11]], [0] * 11)
        self.assertAlmostEqual(paid[11].cpp2, 216, places=6)

    def test_a_payment_beside_the_paycheque_has_no_second_exemption(self):
        first = contributions_on(5000, PaidEarlier(), LAW.payroll)
        beside = contributions_on(1000, PaidEarlier(5000, first.cpp_wages, exemption_used=True), LAW.payroll)
        self.assertAlmostEqual(beside.cpp, 59.50, places=6)

    def test_the_months_cpp_applies_to(self):
        def months(birth_year, birth_month, year):
            return list(pensionable_months(birth_year, birth_month, year, LAW.payroll))

        self.assertEqual(months(1980, 5, 2026), list(range(1, 13)))
        self.assertEqual(months(2008, 5, 2026), list(range(6, 13)))  # 18 in May: from June
        self.assertEqual(months(1956, 5, 2026), [1, 2, 3, 4, 5])  # 70 in May: through May
        self.assertEqual(months(1955, 5, 2026), [])
        self.assertEqual(months(2009, 5, 2026), [])


class TestTheReturn(unittest.TestCase):
    def test_two_employers_over_contribute(self):
        # Two jobs of 60,000: each withholds (60,000 - 3,500) x 5.95% = 3,361.75 and EI 978. Required: 4,230.45 and
        # CPP2 416 on 120,000, so 6,723.50 - 4,646.45 = 2,077.05 back; EI 1,956 - 1,123.07 = 832.93 back.
        found = settle_contributions(
            slips=(60000, 60000), cpp=6723.50, cpp2=0.0, ei=1956.0, profit=0.0, law=LAW.payroll
        )
        self.assertAlmostEqual(found.cpp_refund, 2077.05, places=6)
        self.assertAlmostEqual(found.ei_refund, 832.93, places=6)
        self.assertAlmostEqual(found.cpp_credit_base, 3519.45, places=6)
        self.assertAlmostEqual(found.enhanced_deduction, 711 + 416, places=6)
        self.assertAlmostEqual(found.ei_credit_base, 1123.07, places=6)

    def test_ei_on_small_earnings_is_refunded(self):
        # Form T2204: all but the earnings above 2,000 come back (line 8), and at most those are credited (line 16).
        # 1.63% of 1,800 is 29.34; of 2,010, 32.763, less 10; of 2,040, 33.252, below 40. Two employers count together.
        cases = (((1800,), 29.34, 29.34), ((2010,), 32.763, 22.763), ((2040,), 33.252, 0), ((900, 950), 30.155, 30.155))
        for slips, paid, refund in cases:
            with self.subTest(slips=slips):
                found = settle_contributions(slips=slips, cpp=0, cpp2=0, ei=paid, profit=0, law=LAW.payroll)
                self.assertAlmostEqual(found.ei_refund, refund, places=6)
                self.assertAlmostEqual(found.ei_credit_base, paid - refund, places=6)
        # Less withheld than required, 652 on 40,000: nothing back, and nothing more to pay.
        found = settle_contributions(slips=(40000,), cpp=0, cpp2=0, ei=647, profit=0, law=LAW.payroll)
        self.assertEqual((found.ei_refund, found.ei_credit_base), (0, 647))

    def test_part_of_a_year_refunds_the_unused_exemption(self):
        # Six months of 5,000 had half the exemption: (30,000 - 1,750) x 5.95% = 1,680.875; required
        # (30,000 - 3,500) x 5.95% = 1,576.75.
        found = settle_contributions(slips=(30000,), cpp=1680.875, cpp2=0, ei=489.0, profit=0, law=LAW.payroll)
        self.assertAlmostEqual(found.cpp_refund, 104.125, places=6)

    def test_self_employment_pays_both_halves(self):
        # Profit 50,000: 46,500 x 9.9% = 4,603.50 base and x 2% = 930 additional.
        found = settle_contributions(slips=(), cpp=0, cpp2=0, ei=0, profit=50000, law=LAW.payroll)
        self.assertAlmostEqual(found.self_employed_payable, 5533.50, places=6)
        self.assertAlmostEqual(found.self_employed_credit_base, 2301.75, places=6)
        self.assertAlmostEqual(found.self_employed_deduction, 3231.75, places=6)
        # Profit 78,000: the maximum 8,460.90 and CPP2 on 3,400 x 8% = 272.
        found = settle_contributions(slips=(), cpp=0, cpp2=0, ei=0, profit=78000, law=LAW.payroll)
        self.assertAlmostEqual(found.self_employed_payable, 8460.90 + 272, places=6)

    def test_self_employment_beside_a_job_uses_the_room_the_job_left(self):
        # Pay of 50,000 used 46,500 of the 71,100; a profit of 30,000 has 24,600 left at 11.9% = 2,927.40, and 5,400
        # above 74,600 at 8% = 432.
        found = settle_contributions(slips=(50000,), cpp=2766.75, cpp2=0, ei=815, profit=30000, law=LAW.payroll)
        self.assertAlmostEqual(found.self_employed_payable, 2927.40 + 432, places=6)
        self.assertEqual(found.cpp_refund, 0)


#: A payment nothing is contributed on.
NOTHING = Contributions(cpp_wages=0, cpp2_wages=0, ei_wages=0, cpp_base=0, cpp_additional=0, cpp2=0, ei=0)


class TestWithholding(unittest.TestCase):
    def tax(self, **changes):
        inputs = {"age": 40, "bonus": 0.0, "earlier_bonuses": 0.0, "earlier": PaidEarlier(), "law": LAW, **changes}
        return paycheque_tax(**inputs)

    def after(self, months: int, monthly: float, now: float, bonus: float = 0.0, law=LAW):
        """The tax on a month's pay of ``now`` and a ``bonus``, after ``months`` of ``monthly`` from the same employer."""
        ceiling = law.payroll.cpp_ympe - law.payroll.cpp_basic_exemption
        cpp_wages = min(ceiling, months * (monthly - law.payroll.cpp_basic_exemption / 12))
        earlier = PaidEarlier(months * monthly, cpp_wages)
        paid = contributions_on(now + bonus, earlier, law.payroll)
        return self.tax(regular=now, bonus=bonus, paid=paid, earlier=earlier, law=law)

    def test_a_monthly_paycheque_of_80000_a_year(self):
        # A = 12 x (6,666.67 - 63.75) = 79,235. Federal 8,193.22 + 20,712 x 20.5% = 12,439.18, less 14% of
        # 16,452 + 3,519.45 + 1,123.07 + 1,501 = 3,163.3728: 9,275.8072 / 12.
        federal, ontario = self.tax(regular=80000 / 12, paid=contributions_on(80000 / 12, PaidEarlier(), LAW.payroll))
        self.assertAlmostEqual(federal, 9275.8072 / 12, places=6)
        # Ontario 2,721.4955 + 25,344 x 9.15% = 5,040.4715, less 5.05% of 17,631.52 = 890.39176, plus the premium 750.
        self.assertAlmostEqual(ontario, 4900.07974 / 12, places=6)

    def test_a_bonus_is_taxed_at_the_rate_it_reaches(self):
        # On 80,000 a year (CPP and EI at their maximums) 10,000 is taxed at 20.5% and 9.15%.
        without = self.tax(regular=80000 / 12, paid=NOTHING)
        federal, ontario = self.tax(regular=80000 / 12, paid=NOTHING, bonus=10000)
        self.assertAlmostEqual(federal - without[0], 2050, places=6)
        self.assertAlmostEqual(ontario - without[1], 915, places=6)
        beside = self.tax(regular=80000 / 12, paid=NOTHING, bonus=10000, beside=True)
        self.assertAlmostEqual(beside[0], 2050, places=6)

    def test_after_a_fall_in_pay_the_maximums_paid_are_credited(self):
        # Nine months of 10,000 paid the year's 3,519.45 and 1,123.07. On 2,500 a month, nothing more is contributed:
        # 14% of 30,000 - 16,452 - 1,501 - 4,642.52 = 1,036.6272.
        federal, ontario = self.after(9, 10000, 2500)
        self.assertAlmostEqual(federal, 1036.6272 / 12, places=6)
        # 5.05% of 30,000 - 12,989 - 4,642.52 = 624.60824, above twice the tax reduction's 300; and the premium 300.
        self.assertAlmostEqual(ontario, 924.60824 / 12, places=6)

    def test_after_a_fall_in_pay_what_was_paid_is_credited(self):
        # Ten months of 5,000 paid 47,083.33 x 4.95% = 2,330.625 and 815, more than a year of 3,000 would (1,608.75 and
        # 586.80). The first additional CPP is 2,708.33 x 1% a month: 36,000 - 325 = 35,675 is taxed.
        federal, ontario = self.after(10, 5000, 3000)
        self.assertAlmostEqual(federal, 0.14 * (35675 - 16452 - 1501 - 3145.625) / 12, places=6)
        self.assertAlmostEqual(ontario, (0.0505 * (35675 - 12989 - 3145.625) + 300) / 12, places=6)

    def test_the_payroll_calculator_after_a_fall_in_pay(self):
        """A result of the CRA's Payroll Deductions Online Calculator for January 2027: 2,674.03 after pay of 47,785.13
        with 2,546.39 of CPP and 783.68 of EI withheld."""
        law = CONFIG.for_year(2027).this_year
        earlier = PaidEarlier(47785.13, 2546.39 / 0.0575)
        paid = contributions_on(2674.03, earlier, law.payroll)
        federal, ontario = self.tax(regular=2674.03, paid=paid, earlier=earlier, law=law)
        self.assertAlmostEqual(federal, 122.46, delta=0.02)
        self.assertAlmostEqual(ontario, 90.88, delta=0.02)

    def test_the_month_a_maximum_is_reached_credits_it(self):
        # Eight months of 8,500 leave 71,100 - 65,666.67 = 5,433.33 of CPP and 900 of EI: a month of 6,000 pays both, but
        # a year of it is 68,500 and 72,000. CPP is credited in full, 3,519.45. A = 12 x (6,000 - 54.3333) = 71,348.
        federal, _ = self.after(8, 8500, 6000)
        self.assertAlmostEqual(
            federal,
            (0.14 * 58523 + 0.205 * (71348 - 58523) - 0.14 * (16452 + 1501 + 3519.45 + 1123.07)) / 12,
            places=6,
        )

    def test_the_months_after_a_large_bonus(self):
        # 3,000 a month and 75,000 in January paid both maximums. From May nothing is contributed:
        # 14% of 36,000 - 16,452 - 1,501 - 4,642.52 = 1,876.6272.
        earlier = PaidEarlier(87000, 71100)
        federal, _ = self.tax(regular=3000, paid=NOTHING, earlier=earlier, earlier_bonuses=75000)
        self.assertAlmostEqual(federal, 1876.6272 / 12, places=6)

    def test_a_bonus_after_a_fall_in_pay(self):
        # Both maximums are credited with the bonus and without it: 5,000 more is taxed at 14% and 5.05%.
        without, found = self.after(9, 10000, 2500), self.after(9, 10000, 2500, bonus=5000)
        self.assertAlmostEqual(found[0] - without[0], 700, places=6)
        self.assertAlmostEqual(found[1] - without[1], 252.5, places=6)

    def test_a_bonus_adds_its_own_contributions_to_those_paid(self):
        # After ten months of 5,000, 3,000 and a bonus of 1,000: a quarter of the 3,708.33 CPP is on and of the 4,000 EI
        # is on is the bonus's. It adds 1,000 less 9.270833 of additional CPP, and credits of 45.890625 and 16.30.
        earlier = PaidEarlier(50000, 565000 / 12)
        paid = contributions_on(4000, earlier, LAW.payroll)
        federal, _ = self.tax(regular=3000, bonus=1000, paid=paid, earlier=earlier)
        regular = 12 * (3000 - paid.enhanced * 0.75)
        base = 0.14 * (regular - 16452 - 1501 - 3145.625) / 12
        self.assertAlmostEqual(federal - base, 0.14 * (1000 - 9.270833333 - 45.890625 - 16.30), places=6)

    def test_steady_pay_and_a_rise_are_unchanged(self):
        first = self.after(0, 5000, 5000)
        for months in (3, 11):
            for before in (5000, 3000):
                with self.subTest(months=months, before=before):
                    found = self.after(months, before, 5000)
                    self.assertAlmostEqual(found[0], first[0], places=6)
                    self.assertAlmostEqual(found[1], first[1], places=6)

    def test_a_pension_claims_the_age_and_pension_amounts(self):
        # 40,000 a year at 71 is 1,727.60 federal, 953.0865 Ontario and a premium of 450.
        federal, ontario = pension_tax(age=71, amount=40000 / 12, law=LAW)
        self.assertAlmostEqual(federal * 12, 1727.60, places=6)
        self.assertAlmostEqual(ontario * 12, 1403.0865, places=6)

    def test_the_lump_sum_rates(self):
        for amount, tax in ((5000, 500), (5001, 1000.20), (15000, 3000), (20000, 6000)):
            self.assertAlmostEqual(lump_sum_tax(amount, LAW.payroll), tax, places=6)
        # The rate is for the year's payments together: 4,000 after 4,000.
        self.assertAlmostEqual(lump_sum_tax(4000, LAW.payroll, earlier=4000), 800, places=6)


def employee(**person) -> dict:
    """A worker in Ontario paid 80,000 a year."""
    return {
        "meta": {
            "name": "ca-pay",
            "start_year": 2026,
            "end_year": 2026,
            "default_country": "CA",
            "accepted_warnings": [
                "zero_growth",
                "country_feature_not_modeled",
                "country_data_partial",
                "public_pension_not_claimed",
            ],
        },
        "people": [
            {
                "id": "pat",
                "name": "Pat",
                "age": 40,
                "birth": "1986-01",
                "retirement_age": 65,
                "residency": [{"country": "CA", "province": "ON"}],
                "spending": {"amount_annual": 24000, "growth_pct": 0},
                "accounts": [
                    {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 10000, "interest_pct": 0}
                ],
                "jobs": [{"id": "job", "company": "Example Analytics", "salary_annual": 80000}],
                **person,
            }
        ],
    }


def run(spec: dict):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    result = model.run()
    return model, result


def returned(result, model, who: str, year: int):
    return result.tax_returns.result(("CA", year, model.household.people[who].unique_id))


class TestAHousehold(unittest.TestCase):
    def test_an_employees_year(self):
        model, result = run(employee())
        payments = model.household.people["pat"].profile("CA").payments[2026]
        self.assertAlmostEqual(payments.contributions["cpp"], 4230.45, places=6)
        self.assertAlmostEqual(payments.contributions["cpp2"], 216, places=6)
        self.assertAlmostEqual(payments.contributions["ei"], 1123.07, places=6)
        tax = returned(result, model, "pat", 2026)
        self.assertAlmostEqual(tax.detail.lines["T1:22215"], 927, places=6)
        self.assertAlmostEqual(tax.withheld, payments.withheld, places=6)
        # The withholding is close to the year's tax: the difference is CPP2, deducted twelvefold in December only.
        self.assertLess(abs(tax.balance_due), 100)
        checks = {check.item: check for check in model_checks(model, 2026)}
        self.assertEqual(set(checks), {"cpp", "cpp2", "ei"})
        self.assertEqual((checks["cpp"].maximum, checks["ei"].maximum), (71100, 68900))

    def tax_by_month(self, **changes) -> list[float]:
        """The income tax withheld each month of 2026 from 10,000 a month to September, then the ``change_job`` event."""
        event = {"action": "change_job", "person": "pat", "job": "job", "at": {"year": 2026, "month": 10}, **changes}
        spec = employee(jobs=[{"id": "job", "company": "Example Analytics", "salary_annual": 120000}])
        model = build(yaml.safe_dump({**spec, "events": [event]}), seed=1, checks="strict")
        totals = [0.0]
        for _ in range(12):
            model.step()
            totals.append(model.household.people["pat"].profile("CA").payments[2026].withheld)
        return [after - before for before, after in itertools.pairwise(totals)]

    def test_a_cut_in_pay_is_credited_with_the_contributions_paid(self):
        # As in test_after_a_fall_in_pay_the_maximums_paid_are_credited.
        for month, tax in enumerate(self.tax_by_month(salary_annual=30000)[9:], 10):
            with self.subTest(month=month):
                self.assertAlmostEqual(tax, (1036.6272 + 924.60824) / 12, places=6)

    def test_a_new_employer_credits_only_what_it_withheld(self):
        # From November (the old job pays through October). A year of 2,500: 26,500 x 4.95% = 1,311.75 and 489 are
        # credited, and 26,500 x 1% = 265 of additional CPP is deducted.
        new = {"id": "new", "company": "Example Consulting LLC", "salary_annual": 30000}
        income, credited = 30000 - 265, 1311.75 + 489
        federal = 0.14 * (income - 16452 - 1501 - credited)
        # Ontario's is above twice the reduction's 300, so nothing is taken off; the premium is 300.
        ontario = 0.0505 * (income - 12989 - credited)
        self.assertGreater(ontario, 600)
        for month, tax in enumerate(self.tax_by_month(stop=True, new_job=new)[10:], 11):
            with self.subTest(month=month):
                self.assertAlmostEqual(tax, (federal + ontario + 300) / 12, places=6)

    def test_the_employers_share(self):
        from ..countries.ca.tax_system import CA_TAX_SYSTEM
        from ..tax_system import Pay

        model = build(yaml.safe_dump(employee()), seed=1)
        (job,) = model.household.people["pat"].jobs
        items = {i.name: i for i in CA_TAX_SYSTEM.payroll(job, Pay(5000, 0, 5000, currency="CAD"))}
        self.assertAlmostEqual(items["cpp"].employer, items["cpp"].employee, places=6)
        self.assertAlmostEqual(items["ei"].employer, 5000 * 0.0163 * 1.4, places=6)

    def test_two_jobs_get_the_over_contribution_back(self):
        jobs = [
            {"id": "a", "company": "Example Analytics", "salary_annual": 60000},
            {"id": "b", "company": "Example Consulting LLC", "salary_annual": 60000},
        ]
        model, result = run(employee(jobs=jobs))
        lines = returned(result, model, "pat", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:44800"], 2077.05, places=4)
        self.assertAlmostEqual(lines["T1:45000"], 832.93, places=4)

    def test_instalments_follow_a_year_with_tax_owing(self):
        """Interest has no withholding: 2026's tax is the prior-year option's 2027 instalments, a quarter each time."""
        savings = {"kind": "bank", "id": "s", "company": "Credit Union", "balance": 2000000, "interest_pct": 4}
        bank = {"kind": "bank", "id": "b", "company": "Community Bank", "balance": 200000, "interest_pct": 0}
        spec = employee(jobs=[], accounts=[{**bank, "primary": True}, {**savings, "reserve": True}])
        spec["meta"]["end_year"] = 2028
        model, result = run(spec)
        first, second = returned(result, model, "pat", 2026), returned(result, model, "pat", 2027)
        self.assertEqual(first.instalments_paid, 0)
        self.assertAlmostEqual(second.instalments_paid, first.total, places=4)
        self.assertAlmostEqual(second.balance_due, second.total - first.total, places=4)


def model_checks(model, year: int):
    from ..countries.ca.tax_system import CA_TAX_SYSTEM

    return CA_TAX_SYSTEM.payroll_checks(model, year)


if __name__ == "__main__":
    unittest.main()
