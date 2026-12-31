# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The underpayment penalty of last year's return after a death from January to April.

IRM 20.1.3.3.1.1.5: a decedent's penalty is "computed on any underpayment from the installment due date to the earlier of
the date paid, or the date of death", and a joint return is a decedent's only when both spouses have died, the later date
counting."""

import datetime
import unittest

from ..account.bank import BankAccount
from ..config.financial_config import default_financial_config
from ..countries.us.profile import us_profile
from ..countries.us.tax.payments import EstimatedPayments
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit

DUE = (datetime.date(2025, 4, 15), datetime.date(2025, 6, 15), datetime.date(2025, 9, 15), datetime.date(2026, 1, 15))


def _interest(required: float, end: datetime.date) -> float:
    """Simple interest on a quarter of ``required`` from each due date to ``end``: 7% through 2025 and in the first
    quarter of 2026 (Rev. Rul. 2024-25 and its successors)."""
    return sum(required / 4 * 0.07 * max(0, (end - due).days) / 365 for due in DUE)


class TestADeathBeforeTheReturnIsDue(unittest.TestCase):
    def _run(self, deaths: dict, *, married=False, heir=True, quarterly=0, end_year=2026):
        config = default_financial_config()
        model = LifeModel(start_year=2025, end_year=end_year, config=config, checks="strict")
        family = Family(model)
        people = {}
        for name in ("Kim", "Lee") if married else ("Kim",):
            person = people[name] = Person(family, name, 45, 100, Spending(model, 0), state="TX")
            BankAccount(person, company="Bank", balance=900_000, interest_pct=0)
        salary = Salary(model, base_annual=200_000, raise_pct=0)
        kim = people["Kim"]
        Job(kim, company="Kim's", role="Owner", salary=salary, pay=BusinessProfit())
        us_profile(kim).estimated_payments = EstimatedPayments(
            quarterly=quarterly, prior_year_tax=20_000, prior_year_agi=90_000
        )
        if married:
            kim.get_married(people["Lee"])
        if heir:
            child = people["Max"] = Person(family, "Max", 20, 100, Spending(model, 0), state="TX")
            BankAccount(child, company="Bank", balance=1_000, interest_pct=0)
        LifeEvents(model, [LifeEvent(2026, "death", people[n].die, month=month) for n, month in deaths.items()])
        result = model.run()
        self.assertEqual([record for record in result.conservation() if not record.ok], [])
        (filed,) = [r for r in model.tax_returns.values() if r.year == 2025 and "Kim" in r.member_names]
        return model, filed

    def _paid_in_april(self, model) -> float:
        return sum(e.amount for e in model.ledger.entries if e.cause == "2025 balance due")

    def test_the_interest_ends_with_the_death(self):
        for month in (1, 2, 3, 4):
            with self.subTest(month=month):
                model, filed = self._run({"Kim": month})
                end = datetime.date(2026, month, 1)
                self.assertAlmostEqual(filed.estimated_tax_penalty, _interest(20_000, end), places=2)
                tax = filed.tax_for_estimates
                self.assertAlmostEqual(filed.amount_owed, tax + filed.estimated_tax_penalty, places=2)
                # Max, the heir, pays it.
                self.assertAlmostEqual(self._paid_in_april(model), filed.amount_owed, places=2)

    def test_the_living_and_a_later_death_are_charged_to_april(self):
        for deaths in ({}, {"Kim": 5}):
            with self.subTest(deaths=deaths):
                _, filed = self._run(deaths)
                self.assertAlmostEqual(
                    filed.estimated_tax_penalty, _interest(20_000, datetime.date(2026, 4, 15)), places=2
                )

    def test_a_joint_return_goes_by_the_later_death(self):
        for deaths, end in (
            ({"Kim": 2}, datetime.date(2026, 4, 15)),
            ({"Kim": 2, "Lee": 3}, datetime.date(2026, 3, 1)),
            ({"Lee": 1, "Kim": 3}, datetime.date(2026, 3, 1)),
        ):
            with self.subTest(deaths=deaths):
                model, filed = self._run(deaths, married=True)
                self.assertAlmostEqual(filed.estimated_tax_penalty, _interest(20_000, end), places=2)
                self.assertAlmostEqual(self._paid_in_april(model), filed.amount_owed, places=2)

    def test_the_estate_of_somebody_with_no_heir(self):
        _, filed = self._run({"Kim": 2}, heir=False)
        self.assertAlmostEqual(filed.estimated_tax_penalty, _interest(20_000, datetime.date(2026, 2, 1)), places=2)

    def test_a_refund_is_larger(self):
        # The four payments come late: 60,000 in January is more than the tax, and the penalty comes off the refund.
        model, filed = self._run({"Kim": 2}, quarterly=[0, 0, 0, 60_000])
        self.assertGreater(filed.overpayment, 0)
        self.assertGreater(filed.estimated_tax_penalty, 0)
        self.assertAlmostEqual(
            filed.overpayment, 60_000 - filed.tax_for_estimates - filed.estimated_tax_penalty, places=2
        )
        received = sum(e.amount for e in model.ledger.entries if "refund" in str(e.cause) and e.year == 2026)
        self.assertAlmostEqual(received, filed.overpayment, places=2)


if __name__ == "__main__":
    unittest.main()
