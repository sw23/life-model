# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The invariant ``no_draw_above_cash_floor`` with an emergency reserve, and in the year of a wedding or a death."""

import unittest
import warnings
from unittest import mock

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount
from ..dependents.child import Child
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import MortalityMode, Person, Spending
from ..work.job import Job, Salary
from .spec_helpers import fixture_config


def _violations(model: LifeModel) -> list:
    """The rule's violations over a run of ``model``."""
    model.checks = "warn"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.run()
    others = [v for v in model.invariant_violations if v.invariant != "no_draw_above_cash_floor"]
    assert not others, others
    return list(model.invariant_violations)


def _model(years: int = 1) -> LifeModel:
    return LifeModel(start_year=2026, end_year=2025 + years, seed=1, config=fixture_config())


class TestReserveDraws(unittest.TestCase):
    """A draw from a reserve bank account is posted as a transfer between two banks of the household."""

    def _parent(self) -> Person:
        model = LifeModel(start_year=2026, end_year=2026, seed=1)  # the live config: the fixture has no EITC
        parent = Person(Family(model), "Alex", 35, 65, Spending(model, base_annual=36000))
        BankAccount(parent, company="Checking", balance=100, interest_pct=0)
        BankAccount(parent, company="Reserve", balance=60000, interest_pct=0, reserve=True)
        Job(parent, company="Acme", salary=Salary(model, base_annual=30000))
        Child(parent, "Kid", birth_year=2020)
        return parent

    def _draw_more_than_asked(self, extra: float, months):
        """The waterfall's reserve step takes ``extra`` too much in ``months``."""
        draw = Person.draw_reserves

        def draw_reserves(person, amount, **limits):
            return draw(person, amount + (extra if person.model.month in months else 0.0), **limits)

        return mock.patch.object(Person, "draw_reserves", draw_reserves)

    def test_a_refund_after_the_months_draw_is_no_violation(self):
        parent = self._parent()
        self.assertEqual(_violations(parent.model), [])
        # December drew on the reserve for the bills, and then the refundable credits reached the bank and stayed.
        december = [e for e in parent.model.ledger.entries if e.month == 12]
        self.assertTrue(any(e.kind == "transfer" and e.cause == "pay 2026-12 bills" for e in december))
        self.assertGreater(parent.primary_bank_account.balance, 1)

    def test_a_reserve_draw_above_the_floor_is_reported(self):
        found = _violations_of(self._parent(), self._draw_more_than_asked(500, {3}))
        self.assertEqual([(v.year, v.month) for v in found], [(2026, 3)])
        self.assertAlmostEqual(found[0].amount, 500, places=2)

    def test_the_refund_does_not_hide_a_draw_above_the_floor(self):
        found = _violations_of(self._parent(), self._draw_more_than_asked(500, {12}))
        self.assertEqual([(v.year, v.month) for v in found], [(2026, 12)])
        self.assertAlmostEqual(found[0].amount, 500, places=2)


def _violations_of(person: Person, patch) -> list:
    with patch:
        return _violations(person.model)


class TestADrawForAnEstateTax(unittest.TestCase):
    """In December Kid sells what Pat left to pay the estate tax, and then the year's return pays refundable credits."""

    def _heir(self) -> Person:
        model = LifeModel(start_year=2026, end_year=2026, seed=1)  # the live config: the fixture has no EITC
        family = Family(model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 81, "birth": "1945-12"}
        pat = Person(family, "Pat", None, 65, Spending(model, base_annual=0), **dies)
        kid = Person(family, "Kid", 40, 65, Spending(model, base_annual=0))
        BankAccount(kid, company="K", balance=0, interest_pct=0)
        BrokerageAccount(pat, company="PB", balance=18_000_000, growth_pct=0)
        Job(kid, company="Acme", salary=Salary(model, base_annual=20000))
        Child(kid, "Junior", birth_year=2018, cost_annual=0)
        return kid

    def test_a_refund_after_the_tax_is_paid_is_no_violation(self):
        kid = self._heir()
        self.assertEqual(_violations(kid.model), [])
        causes = [e.cause for e in kid.model.ledger.entries if e.month == 12]
        self.assertIn("raise cash for estate tax on Pat's estate", causes)
        self.assertGreater(kid.primary_bank_account.balance, 1)  # the credits, less the payroll tax

    def test_a_sale_of_more_than_the_tax_is_reported(self):
        raise_cash = PaymentUnit._raise_cash
        too_much = lambda unit, source, amount, **how: raise_cash(unit, source, amount + 500, **how)
        found = _violations_of(self._heir(), mock.patch.object(PaymentUnit, "_raise_cash", too_much))
        self.assertEqual([(v.year, v.month) for v in found], [(2026, 12)])
        self.assertAlmostEqual(found[0].amount, 500, places=2)


class TestTheYearOfAWedding(unittest.TestCase):
    """Until the wedding each of the couple pays their own bills, whatever return they file for the year."""

    def _engaged(self, *, kim_bank: float = 200000, lee_bank: float = 1000, kim_brokerage: float = 0):
        model = _model()
        family = Family(model)
        kim = Person(family, "Kim", 58, 50, Spending(model, base_annual=30000))
        lee = Person(family, "Lee", 56, 50, Spending(model, base_annual=30000))
        BankAccount(kim, company="K", balance=kim_bank, interest_pct=0)
        BankAccount(lee, company="L", balance=lee_bank, interest_pct=0)
        BrokerageAccount(lee, company="LB", balance=200000, growth_pct=0)
        if kim_brokerage:
            BrokerageAccount(kim, company="KB", balance=kim_brokerage, growth_pct=0)
        return kim, lee

    def _wed(self, kim: Person, lee: Person, month: int, *before) -> None:
        events = [LifeEvent(2026, "Before the wedding", call, month=month) for call in before]
        LifeEvents(kim.model, [*events, LifeEvent(2026, "Wedding", kim.get_married, lee, month=month)])

    def _months_sold(self, person: Person) -> set[int]:
        events = person.model.event_log.list
        return {e.month for e in events if e.kind.value == "forced_sale" and e.person_id == person.unique_id}

    def _own_cash_unseen(self, person: Person, months):
        """In ``months`` the waterfall of ``person``'s unit sees no cash of theirs, so it sells while they hold some."""
        accounts = PaymentUnit._unit_bank_accounts

        def seen(unit):
            hidden = unit.members[0].model.month in months
            return [a for a in accounts(unit) if not (hidden and a.person is person)]

        return mock.patch.object(PaymentUnit, "_unit_bank_accounts", seen)

    def test_sales_before_the_wedding_are_no_violation(self):
        kim, lee = self._engaged()
        self._wed(kim, lee, 9)
        self.assertEqual(_violations(kim.model), [])
        self.assertEqual(self._months_sold(lee), set(range(1, 9)))
        self.assertEqual(len(kim.model.tax_returns), 1)  # one joint return

    def test_a_sale_earlier_in_the_month_of_the_wedding_is_no_violation(self):
        kim, lee = self._engaged()
        self._wed(kim, lee, 9, lambda: PaymentUnit.for_member(lee).pay_bills(7000))
        self.assertEqual(_violations(kim.model), [])
        self.assertIn(9, self._months_sold(lee))

    def test_a_sale_above_ones_own_cash_before_the_wedding_is_reported(self):
        kim, lee = self._engaged(lee_bank=100000)
        self._wed(kim, lee, 9)
        found = _violations_of(kim, self._own_cash_unseen(lee, {4}))
        self.assertEqual([(v.month, v.person_id) for v in found], [(4, lee.unique_id)])
        self.assertTrue(found[0].message.startswith("Lee: "), found[0].message)

    def test_each_of_the_couple_is_checked_before_the_wedding(self):
        kim, lee = self._engaged(lee_bank=100000, kim_brokerage=100000)
        self._wed(kim, lee, 9)
        accounts = mock.patch.object(PaymentUnit, "_unit_bank_accounts", lambda unit: [])
        found = _violations_of(kim, accounts)
        apart = {(v.month, v.person_id) for v in found if v.month < 9}
        self.assertEqual(apart, {(1, kim.unique_id), (1, lee.unique_id)})

    def test_a_sale_above_the_couples_cash_after_the_wedding_is_reported(self):
        kim, lee = self._engaged()
        self._wed(kim, lee, 9)
        found = _violations_of(kim, self._own_cash_unseen(kim, {10}))
        self.assertEqual([v.month for v in found], [10])
        self.assertIn("Kim", found[0].message)
        self.assertIn("Lee", found[0].message)


class TestTheYearOfADeath(unittest.TestCase):
    """A couple pool their money until one of them dies."""

    def _couple(self) -> tuple[Person, Person]:
        model = _model(2)
        family = Family(model)
        dies = {"mortality_mode": MortalityMode.FIXED_AGE, "death_age": 71, "birth": "1955-07"}
        kim = Person(family, "Kim", None, 60, Spending(model, base_annual=30000), **dies)
        lee = Person(family, "Lee", 66, 60, Spending(model, base_annual=30000))
        kim.get_married(lee, log_event=False)
        BankAccount(kim, company="K", balance=10000, interest_pct=0)
        BankAccount(lee, company="L", balance=10000, interest_pct=0)
        BrokerageAccount(kim, company="KB", balance=200000, growth_pct=0)
        BrokerageAccount(lee, company="LB", balance=200000, growth_pct=0)
        return kim, lee

    def test_sales_before_and_after_the_death_are_no_violation(self):
        kim, _ = self._couple()
        self.assertEqual(_violations(kim.model), [])
        self.assertTrue(kim.is_deceased)
        sold = {(e.year, e.month) for e in kim.model.event_log.list if e.kind.value == "forced_sale"}
        year, month = kim.death_period
        self.assertTrue(any(when < (year, month) for when in sold if when[0] == year))
        self.assertTrue(any(when > (year, month) for when in sold if when[0] == year))

    def test_a_sale_before_the_death_above_the_spouses_cash_is_reported(self):
        kim, lee = self._couple()
        BankAccount(lee, company="L2", balance=100000, interest_pct=0)
        accounts = PaymentUnit._unit_bank_accounts
        seen = lambda unit: [a for a in accounts(unit) if a.person is not lee]
        found = _violations_of(kim, mock.patch.object(PaymentUnit, "_unit_bank_accounts", seen))
        self.assertTrue(found)
        self.assertIn("Kim", found[0].message)
        self.assertIn("Lee", found[0].message)


if __name__ == "__main__":
    unittest.main()
