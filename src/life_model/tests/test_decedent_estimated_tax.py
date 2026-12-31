# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The underpayment penalty on the return of people who have died.

IRM 20.1.3.3.1.1.5 (Deceased Taxpayers): "A penalty for underpayment of estimated tax by a decedent is charged only for
installments due prior to the date of death. The penalty is computed on any underpayment from the installment due date to
the earlier of the date paid, or the date of death." A joint return is a decedent's only when both spouses have died, and
the date is then the later death's. The year is still one of twelve months (IRM 20.1.3.3.1.1.9): each installment is a
quarter of the required annual payment.

A death in a simulated month comes before the month's bills, so it is dated the first of the month."""

import datetime
import unittest

from ..account.bank import BankAccount
from ..config.financial_config import default_financial_config
from ..countries.us.tax.payments import EstimatedPayments, underpayment_penalty
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .spec_helpers import fixture_config

#: Days from each of 2025's due dates to July 1, 2025, and to April 15, 2026.
TO_JULY = (77, 16)
TO_APRIL = (365, 304, 212, 90)


def _interest(amount: float, days) -> float:
    """Simple interest at 7% (every quarter from 2025Q1 to 2025Q4) on ``amount`` for each of ``days``."""
    return sum(amount * 0.07 * d / 365 for d in days)


class TestForm2210(unittest.TestCase):
    def _penalty(self, died: "datetime.date | None", withholding=0.0, estimated=()):
        config = default_financial_config()
        return underpayment_penalty(
            2025,
            10_000,
            withholding,
            list(estimated),
            prior_year_tax=12_000,
            prior_year_agi=90_000,
            separate=False,
            config=config.year_view(config.tax_year(2025)),
            died=died,
        )

    def test_no_installment_was_due_before_a_death_in_march(self):
        form = self._penalty(datetime.date(2025, 3, 1))
        self.assertEqual((form.penalty, form.underpayments), (0.0, (0.0, 0.0, 0.0, 0.0)))
        self.assertEqual(form.required_annual_payment, 9_000)

    def test_two_installments_to_a_death_in_july(self):
        # 2,250 x 7% x 77/365 + 2,250 x 7% x 16/365 = 33.23 + 6.90.
        form = self._penalty(datetime.date(2025, 7, 1))
        self.assertEqual(form.underpayments, (2_250, 2_250, 0.0, 0.0))
        self.assertAlmostEqual(form.penalty, 40.13, places=2)
        self.assertAlmostEqual(form.penalty, _interest(2_250, TO_JULY), places=2)

    def test_an_installment_due_on_the_day_of_death_is_not_charged(self):
        form = self._penalty(datetime.date(2025, 6, 15))
        self.assertAlmostEqual(form.penalty, _interest(2_250, (61,)), places=2)

    def test_what_was_paid_before_the_death_counts(self):
        # 2,000 on April 15 leaves 250 short; June 15's 2,250 pays that first and is 250 short itself.
        form = self._penalty(datetime.date(2025, 7, 1), estimated=[(0, 2_000), (1, 2_250)])
        self.assertAlmostEqual(form.penalty, _interest(250, (61, 16)), places=2)

    def test_withholding_counts_a_quarter_on_each_due_date(self):
        form = self._penalty(datetime.date(2025, 7, 1), withholding=4_000)
        self.assertAlmostEqual(form.penalty, _interest(1_250, TO_JULY), places=2)

    def test_the_living_are_charged_to_april(self):
        self.assertAlmostEqual(self._penalty(None).penalty, _interest(2_250, TO_APRIL), places=2)


class TestReturns(unittest.TestCase):
    """2025 returns of people with a business who pay nothing before January (a safe harbor with no tax to go by would
    owe no penalty, so last year's tax is given)."""

    def _run(self, deaths: "dict[str, int]", *, heir: bool = True):
        config = fixture_config()
        config.apply_scenario("rates", {"tax": {"federal": {"estimated_tax": {"underpayment_rates": {"2025Q1": 7.0}}}}})
        model = LifeModel(start_year=2025, end_year=2026, config=config, checks="strict")
        family = Family(model)
        people = {}
        for name in ("Kim", "Lee"):
            person = people[name] = Person(family, name, 45, 100, Spending(model, 0), state="DEFAULT")
            BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
            if name == "Kim":
                salary = Salary(model, base_annual=1_200_000, raise_pct=0)
                Job(person, company="Kim's", role="Owner", salary=salary, pay=BusinessProfit())
                person.estimated_payments = EstimatedPayments(
                    quarterly=[0, 0, 0, 0], prior_year_tax=20_000, prior_year_agi=90_000
                )
        people["Kim"].get_married(people["Lee"])
        if heir:
            child = Person(family, "Max", 20, 100, Spending(model, 0), state="DEFAULT")
            BankAccount(child, company="Bank", balance=1_000, interest_pct=0)
        LifeEvents(model, [LifeEvent(2025, "death", people[n].die, month=m) for n, m in deaths.items()])
        model.run()
        (filed,) = [r for r in model.tax_returns.values() if r.year == 2025 and "Kim" in r.member_names]
        self.assertEqual(filed.required_annual_payment, 20_000)
        return filed

    def test_a_couple_who_both_die_is_charged_to_the_later_death(self):
        for heir in (True, False):
            with self.subTest(heir=heir):
                filed = self._run({"Kim": 5, "Lee": 7}, heir=heir)
                self.assertEqual(sorted(filed.member_names), ["Kim", "Lee"])
                self.assertAlmostEqual(filed.estimated_tax_penalty, _interest(5_000, TO_JULY), places=2)

    def test_a_couple_who_both_die_before_april_is_not_charged(self):
        self.assertEqual(self._run({"Kim": 2, "Lee": 3}).estimated_tax_penalty, 0.0)

    def test_a_joint_return_with_a_survivor_is_charged_in_full(self):
        for deaths in ({"Kim": 5}, {}):
            with self.subTest(deaths=deaths):
                filed = self._run(deaths)
                self.assertEqual(sorted(filed.member_names), ["Kim", "Lee"])
                self.assertAlmostEqual(filed.estimated_tax_penalty, _interest(5_000, TO_APRIL), places=2)


if __name__ == "__main__":
    unittest.main()
