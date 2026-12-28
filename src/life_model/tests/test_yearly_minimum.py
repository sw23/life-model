# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The year's required minimum withdrawal is one part of an account, the same whichever account holds it."""

import unittest

from ..account.bank import BankAccount
from ..account.registered import RegisteredAccount
from ..account.required import YearlyMinimum
from ..account.rules import AccountRules, RequiredWithdrawals
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from .stub_countries import register_stub_countries, stub_fx_config
from .stub_countries.accounts import ZZ_RIF


class _Account:
    """An account that pays what it has, for a minimum of a tenth of the balance."""

    currency = "USD"
    unique_id = 0

    def __init__(self, person, balance=12_000.0, rule=True):
        self.person, self.model, self.balance = person, person.model, balance
        self.stat_required_min_distrib = 0.0
        required = RequiredWithdrawals(lambda p, y: 70, lambda p, y, age: 10.0) if rule else None
        self.rules = AccountRules(required_withdrawals=required)
        self.minimum = YearlyMinimum(self)

    def pay_required_withdrawal(self, amount):
        paid = min(amount, self.balance)
        self.balance -= paid
        return paid


def _person(age=75, **kwargs) -> Person:
    model = LifeModel(start_year=2026, end_year=2028, seed=1, **kwargs)
    person = Person(Family(model), "Lee", age, 65, Spending(model, base_annual=0))
    BankAccount(person, company="Bank", balance=10_000, interest_pct=0)
    return person


class TestYearlyMinimum(unittest.TestCase):
    def setUp(self):
        self.person = _person()
        self.account = _Account(self.person)
        self.minimum = self.account.minimum
        self.minimum.start_year(self.account.balance)

    def events(self):
        return [(e.person_name, e.amount) for e in self.person.model.event_log.list if e.kind == EventKind.RMD]

    def test_it_is_paid_in_twelfths(self):
        self.assertEqual([round(self.minimum.pay_month(), 9) for _ in range(12)], [100.0] * 12)
        self.assertAlmostEqual(self.minimum.remaining(), 0.0)
        self.assertAlmostEqual(self.account.stat_required_min_distrib, 1_200.0)

    def test_nothing_is_due_without_a_rule_or_before_the_age(self):
        for account in (_Account(self.person, rule=False), _Account(_person(age=60))):
            account.minimum.start_year(account.balance)
            paid = (account.minimum.pay_month(), account.minimum.pay_rest(), account.minimum.remaining())
            self.assertEqual((account.minimum.amount, *paid, account.balance), (0, 0, 0, 0, 12_000.0))

    def test_other_withdrawals_count_toward_it(self):
        self.minimum.count(1_050.0)
        self.assertEqual(self.minimum.pay_month(), 100.0)
        self.assertAlmostEqual(self.minimum.pay_month(), 50.0)
        self.assertEqual(self.minimum.pay_month(), 0.0)

    def test_the_rest_can_be_paid_early(self):
        self.minimum.pay_month()
        self.assertAlmostEqual(self.minimum.pay_rest(), 1_100.0)
        self.assertEqual((self.minimum.pay_rest(), self.minimum.pay_month()), (0.0, 0.0))

    def test_an_amount_met_at_the_start_lowers_the_months(self):
        self.minimum.reduce(600.0)
        self.assertEqual(self.minimum.pay_month(), 50.0)
        self.minimum.reduce(5_000.0)
        self.assertEqual((self.minimum.amount, self.minimum.remaining()), (0.0, 0.0))

    def test_an_empty_account_pays_what_it_has(self):
        self.account.balance = 150.0
        self.assertEqual([self.minimum.pay_month() for _ in range(3)], [100.0, 50.0, 0.0])
        self.assertEqual(self.minimum.taken, 150.0)

    def test_a_new_year_starts_again_with_what_was_already_withdrawn(self):
        self.minimum.pay_rest()
        self.minimum.start_year(6_000.0, other=580.0)
        self.assertEqual((self.minimum.amount, self.minimum.taken, self.minimum.taken_early), (600.0, 0.0, False))
        self.assertAlmostEqual(self.minimum.pay_month(), 20.0)

    def test_each_recipient_gets_one_event_a_year(self):
        heir = Person(self.person.family, "Sam", 70, 65, Spending(self.person.model, base_annual=0))
        self.minimum.pay_month()
        self.minimum.pay_month()
        self.account.person = heir
        self.minimum.pay_month()
        self.minimum.close_year()
        self.assertEqual(self.events(), [("Lee", 200.0), ("Sam", 100.0)])
        self.minimum.close_year()
        self.assertEqual(len(self.events()), 2)


class TestTheAccountsHoldOne(unittest.TestCase):
    def test_rmd_for_year_reads_the_part(self):
        person = _person()
        for account in (TraditionalIRA(person, balance=100_000), Job401kAccount(owner=person, pretax_balance=100_000)):
            with self.subTest(type(account).__name__):
                account.on_year_start()
                self.assertGreater(account.rmd_for_year, 0)
                self.assertEqual(account.rmd_for_year, account.minimum.amount)

    def test_events_are_in_the_reporting_currency(self):
        config = stub_fx_config()
        config.apply_scenario("usd", {"economy": {"currencies": {"USD": {"inflation": 2.0}}}})
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026, seed=1, config=config, reporting_currency="ZZD")
        person = Person(Family(model), "Lee", 75, 65, Spending(model, base_annual=0))
        BankAccount(person, company="Bank", balance=10_000, interest_pct=0, currency="USD")
        ira = TraditionalIRA(person, balance=100_000, growth_pct=0)
        model.run()
        (event,) = [e for e in model.event_log.list if e.kind == EventKind.RMD]
        self.assertNotEqual(person.in_reporting(1.0, "USD"), 1.0)
        self.assertAlmostEqual(event.amount, person.in_reporting(ira.rmd_for_year, "USD"), places=2)

    def test_a_registered_accounts_other_withdrawals_count(self):
        register_stub_countries(self)
        model = LifeModel(start_year=2026, end_year=2026, seed=1, config=stub_fx_config())
        person = Person(Family(model), "Zoe", 74, 65, Spending(model, base_annual=0), country="ZZ")
        BankAccount(person, company="ZZ Bank", balance=5_000, interest_pct=0, currency="ZZD")
        account = RegisteredAccount(person, ZZ_RIF, balance=150_000, opening_room=0.0, growth_pct=0)
        account.on_year_start()
        account.distribute(1_000.0)
        account.distribute(500.0, required=True)
        self.assertEqual(account.minimum.other, 1_000.0)


if __name__ == "__main__":
    unittest.main()
