# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Two payers of the last instalment of one return.

A tax year's last instalment falls in the January after it (Form 1040-ES), when the return's balance is already
accrued: what the payers send first covers the balance due, and what is over it is a refund, received in the settlement
month. The balance due is one amount however many people pay toward it."""

import datetime
import unittest
import warnings

from ..account.bank import BankAccount
from ..countries.us.tax.federal import FilingStatus
from ..countries.us.tax.payments import EstimatedPayments
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..tax_system import Instalment, TaxCalendar
from ..work.job import Job, Salary
from ..work.pay import BusinessProfit
from .spec_helpers import fixture_config
from .stub_currency_household import stub_config
from .test_tax_payments_per_system import PaystubSystem, _register


def _couple(quarterly: "tuple[float | None, float | None]", *, end_year: int = 2026):
    """A joint return with a business of 150,000 each; each spouse pays their ``quarterly`` estimates."""
    model = LifeModel(start_year=2025, end_year=end_year, config=fixture_config(), checks="strict")
    family = Family(model)
    people = []
    for name, amount in zip(("Kim", "Lee"), quarterly, strict=True):
        person = Person(family, name, 40, 67, Spending(model, 0), state="DEFAULT")
        BankAccount(person, company="Bank", balance=300_000, interest_pct=0)
        salary = Salary(model, base_annual=150_000, raise_pct=0)
        Job(person, company=f"{name}'s", role="Owner", salary=salary, pay=BusinessProfit())
        if amount is not None:
            person.estimated_payments = EstimatedPayments(
                quarterly=amount, prior_year_tax=70_000, prior_year_agi=280_000
            )
        people.append(person)
    people[0].get_married(people[1])
    model.run()
    return model, people


def _settled(model, person) -> "tuple[float, float, float]":
    """Paid in January toward the 2025 balance due and to the refund, and what April 2026 brings (paid less received)."""
    due, refund = f"TaxDue:{person.unique_id}", f"TaxRefund:{person.unique_id}"
    entries = [e for e in model.ledger.entries if e.year == 2026]
    january = [e for e in entries if e.month == 1]
    return (
        sum(e.amount for e in january if e.to_account == due),
        sum(e.amount for e in january if e.to_account == refund),
        sum(e.amount for e in entries if e.month == 4 and e.to_account == due)
        - sum(e.amount for e in entries if e.month == 4 and e.from_account == refund),
    )


class TestTwoSpousesOneReturn(unittest.TestCase):
    def _check(self, quarterly) -> None:
        model, people = _couple(quarterly)
        (filed,) = [r for r in model.tax_returns.values() if r.year == 2025]
        self.assertEqual(filed.filing_status, FilingStatus.MARRIED_FILING_JOINTLY.name)
        each = [amount or 0.0 for amount in quarterly]
        self.assertAlmostEqual(filed.total_payments, 4 * sum(each), places=2)
        # What December leaves due: the tax less three instalments of each payer, more than either still pays.
        owed = filed.total_tax - 3 * sum(each)
        self.assertGreater(owed, max(each))
        to_balance, to_refund, april = _settled(model, people[0])
        self.assertAlmostEqual(to_balance, min(owed, sum(each)), places=1)
        self.assertAlmostEqual(to_refund, max(0.0, sum(each) - owed), places=1)
        self.assertAlmostEqual(april, filed.total_tax - filed.total_payments, places=1)
        self.assertAlmostEqual(april, filed.amount_owed - filed.overpayment + filed.state_balance_due, places=1)

    def test_an_overpayment_by_two_equal_payers_is_refunded_in_april(self):
        self._check((13_000, 13_000))

    def test_an_underpayment_by_two_payers_is_paid_in_april(self):
        self._check((12_000, 12_000))


class TestOnePayer(unittest.TestCase):
    def test_a_single_payer_of_the_couple(self):
        for quarterly in ((26_000, None), (None, 26_000)):
            with self.subTest(quarterly=quarterly):
                model, people = _couple(quarterly)
                (filed,) = [r for r in model.tax_returns.values() if r.year == 2025]
                owed = filed.total_tax - 78_000
                to_balance, to_refund, april = _settled(model, people[0])
                self.assertAlmostEqual(to_balance, owed, places=1)
                self.assertAlmostEqual(to_refund, 26_000 - owed, places=1)
                self.assertAlmostEqual(april, owed - 26_000, places=1)


class JanuarySystem(PaystubSystem):
    """Paystub with one instalment for the year, due the January after it (the return's balance is accrued without
    it), paid by each member."""

    calendar = TaxCalendar(settlement_month=3, settlement_day=31, instalment_dates=((1, 1, 15),))

    def pays_during_year(self, unit, year):
        return True

    def instalments(self, unit, year, month):
        due = datetime.date(year, 1, 15)
        if year == unit.members[0].model.start_year:
            return []
        return [Instalment(year - 1, due, self.instalment, member=m, description="January") for m in unit.members]


class SettledInJanuary(JanuarySystem):
    """The same, with the balance due at the end of the month of the instalment."""

    calendar = TaxCalendar(settlement_month=1, settlement_day=31, instalment_dates=((1, 1, 15),))


class TestAnotherSystem(unittest.TestCase):
    """A stub country taxes two spouses on their own; the payment unit holds one balance for both."""

    def _run(self, instalment: float, system=JanuarySystem):
        _register(self, system(withholding_pct=0.0, instalment=instalment))
        model = LifeModel(start_year=2026, end_year=2027, seed=1, checks="strict", config=stub_config())
        family = Family(model)
        people = [Person(family, name, 40, 65, Spending(model, 0), country="ZZ") for name in ("Zed", "Yan")]
        for person in people:
            Job(person, company="Works", salary=Salary(model, base_annual=60_000, raise_pct=0))
            BankAccount(person, company="Bank", balance=50_000, interest_pct=0.0)
        people[0].get_married(people[1])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.run()
        head = people[0].unique_id
        paid = {"due": 0.0, "refund": 0.0, "march": 0.0}
        for e in model.ledger.entries:
            if e.kind != "tax" or e.year != 2027 or e.month not in (1, 3):
                continue
            if e.month == 1 and e.to_account == f"TaxDue:{head}:ZZ":
                paid["due"] += e.amount
            elif e.month == 1 and e.to_account == f"TaxRefund:{head}:ZZ":
                paid["refund"] += e.amount
            elif e.month == 3 and e.to_account == f"TaxDue:{head}:ZZ":
                paid["march"] += e.amount
            elif e.month == 3 and e.from_account == f"TaxRefund:{head}:ZZ":
                paid["march"] -= e.amount
        return paid

    def test_two_instalments_over_the_balance(self):
        # 10% of 120,000 is due; the two pay 8,000 each: 4,000 comes back in March.
        paid = self._run(8_000.0)
        for name, amount in {"due": 12_000.0, "refund": 4_000.0, "march": -4_000.0}.items():
            self.assertAlmostEqual(paid[name], amount, places=2, msg=name)

    def test_two_instalments_under_the_balance(self):
        paid = self._run(5_000.0)
        for name, amount in {"due": 10_000.0, "refund": 0.0, "march": 2_000.0}.items():
            self.assertAlmostEqual(paid[name], amount, places=2, msg=name)

    def test_the_balance_is_settled_in_the_month_of_the_instalment(self):
        # What is paid on the 15th is not due any more on the 31st: 12,000 in all, whatever the instalments.
        for instalment in (5_000.0, 8_000.0):
            with self.subTest(instalment=instalment):
                paid = self._run(instalment, SettledInJanuary)
                self.assertAlmostEqual(paid["due"], 12_000, places=2)
                self.assertAlmostEqual(paid["refund"], 0, places=2)
                self.doCleanups()  # the next run registers the country again


if __name__ == "__main__":
    unittest.main()
