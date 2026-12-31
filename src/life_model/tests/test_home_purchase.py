# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What a purchase is made of (the down payment, the closing costs, the buyer's standing) is the purchase's, not the
home's: a ``buy_home`` event's fields and the engine's :class:`~life_model.housing.home.HomePurchase`."""

import copy
import unittest

import yaml
from pydantic import ValidationError

from ..account.bank import BankAccount
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import build_household, spec_from_model
from ..spec.migrate import MigrationError, migrate_data, migrate_text, outdated
from .spec_helpers import minimal, spec_of

HOME = {
    "kind": "home",
    "id": "house",
    "purchase_price": 300000,
    "mortgage": {"original_amount": 240000, "rate_pct": 6, "term_years": 30},
    "expenses": {"property_tax_pct": 0, "insurance_pct": 0},
}


def _household(event: dict | None = None, housing: list | None = None, balance: float = 200000) -> dict:
    data = minimal()
    data["meta"]["end_year"] = 2028
    data["people"][0]["accounts"] = [{"kind": "bank", "id": "bank", "balance": balance, "interest_pct": 0}]
    data["people"][0]["housing"] = housing or []
    if event is not None:
        data["events"] = [{"action": "buy_home", "person": "alex", "at": {"year": 2026}, **event}]
    return data


class TestTheEvent(unittest.TestCase):
    def test_the_event_pays_the_down_payment_and_the_closing_costs(self):
        data = _household({"home": HOME, "down_payment": 60000, "closing_cost_pct": 3})
        built = build_household(spec_of(data), collect="month")
        built.model.step()
        home = built.items["house"]
        self.assertEqual((home.purchase.down_payment, home.purchase.closing_cost_pct), (60000, 3))
        rows = [row for row in built.model.ledger if row.cause == "purchase of Home"]
        self.assertAlmostEqual(sum(row.amount for row in rows if row.sink == "closing costs"), 9000)
        self.assertAlmostEqual(home.mortgage.loan_amount, 240000)

    def test_a_home_has_no_purchase_details(self):
        for field in ({"down_payment": 60000}, {"closing_cost_pct": 2}, {"purchase": True}):
            with self.subTest(field=field), self.assertRaises((ValidationError, ValueError)):
                spec_of(_household(housing=[{**HOME, **field}]))

    def test_cash_funding_sets_what_the_event_would(self):
        funding = {
            "closing_costs": 9000,
            "cash_floor": 0,
            "minimum_down_payment": 60000,
            "mortgage_limit": 240000,
            "rate_pct": 6,
            "term_years": 30,
        }
        bare = {key: value for key, value in HOME.items() if key != "mortgage"}
        spec_of(_household({"home": bare, "cash_funding": funding}))
        for extra in ({"down_payment": 1}, {"closing_cost_pct": 2}, {"home": HOME}):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "cash_funding supplies"):
                spec_of(_household({"home": bare, "cash_funding": funding, **extra}))

    def test_a_couple_pays_for_a_home_bought_in_the_first_month_together(self):
        """The spouse's bank pays what the buyer's cannot: nobody raids a retirement account for it."""
        data = _household({"home": HOME, "down_payment": 60000, "closing_cost_pct": 0}, balance=5000)
        buyer = data["people"][0]
        spouse = {**copy.deepcopy(buyer), "id": "sam", "name": "Sam", "jobs": [], "housing": []}
        spouse["accounts"] = [{"kind": "bank", "id": "sam_bank", "balance": 100000, "interest_pct": 0}]
        buyer["accounts"].append({"kind": "traditional_ira", "id": "ira", "balance": 200000, "growth_pct": 0})
        data["people"].append(spouse)
        data["relationships"] = {"marriages": [{"spouses": ["alex", "sam"], "year": 2020}]}
        built = build_household(spec_of(data), collect="month")
        built.model.step()
        self.assertEqual(built.items["ira"].balance, 200000)

    def test_a_home_bought_in_the_run_is_saved_as_one_that_is_owned(self):
        built = build_household(spec_of(_household({"home": HOME, "down_payment": 60000})), collect="month")
        built.model.step()
        (home,) = spec_from_model(built.model).people[0].housing
        self.assertEqual((home.id, home.purchase_year), ("house", 2026))


class TestTheEngine(unittest.TestCase):
    def setUp(self):
        self.model = LifeModel(start_year=2026, end_year=2027)
        self.owner = Person(Family(self.model), "Lee", 50, 100, Spending(self.model, base_annual=0))
        self.bank = BankAccount(self.owner, company="Bank", balance=100000.0, interest_pct=0.0)

    def _home(self, **kwargs) -> Home:
        mortgage = Mortgage(original_amount=240000, start_year=2026, term_years=30, rate_pct=5.0)
        return Home(self.owner, "House", 300000, mortgage=mortgage, expenses=HomeExpenses(self.model), **kwargs)

    def test_a_home_with_a_purchase_is_bought_now(self):
        home = self._home(purchase=HomePurchase(down_payment=60000, closing_cost_pct=2))
        self.assertAlmostEqual(self.bank.balance, 100000 - 60000 - 6000)
        self.assertEqual(home.purchase_period, (2026, 1))

    def test_a_home_without_one_is_already_owned(self):
        home = self._home()
        self.assertEqual((self.bank.balance, home.purchase, home.purchase_period), (100000, None, None))

    def test_the_purchase_fields_are_not_the_homes(self):
        for old in ({"down_payment": 60000}, {"closing_cost_percent": 2}, {"cash_only": True}):
            with self.subTest(old=old), self.assertRaises(TypeError):
                self._home(**old)
        with self.assertRaises(TypeError):  # the old positional form, whose fifth argument was the down payment
            Home(self.owner, "House", 300000, 0.0, 60000, None, HomeExpenses(self.model))


OLD = """\
spec_version: 1
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  - id: alex
    name: Alex
    age: 40
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts:
      - {kind: bank, balance: 100000}
    housing:
      - kind: home
        id: cabin
        purchase_price: 100000
        # Paid in 2019.
        down_payment: 20000  # a fifth
        purchase: false
        closing_cost_pct: 2
        expenses: {property_tax_pct: 1}
      - kind: home
        id: house
        purchase_price: 300000
        # A fifth of it.
        down_payment: 60000
        purchase: true
        closing_cost_pct: 3  # quoted
        mortgage: {original_amount: 240000, rate_pct: 6, term_years: 30}
        expenses: {property_tax_pct: 1}
events:
  # The next one.
  - action: buy_home
    person: alex
    at: {year: 2027}
    home:
      kind: home
      id: condo
      purchase_price: 200000
      # Saved up.
      down_payment: 50000  # a quarter
      closing_cost_pct: 1
      purchase: true
      expenses: {property_tax_pct: 1}
"""

NEW = """\
spec_version: 2
meta: {name: old, start_year: 2026, end_year: 2028}
people:
  - id: alex
    name: Alex
    age: 40
    retirement_age: 65
    spending: {amount_annual: 30000}
    accounts:
      - {kind: bank, balance: 100000}
    housing:
      - kind: home
        id: cabin
        purchase_price: 100000
        # Paid in 2019.
        # a fifth
        expenses: {property_tax_pct: 1}
events:
  # A fifth of it.
  # quoted
  - at: {year: 2026}
    person: alex
    action: buy_home
    home:
      kind: home
      id: house
      purchase_price: 300000
      mortgage: {original_amount: 240000, rate_pct: 6, term_years: 30}
      expenses: {property_tax_pct: 1}
    down_payment: 60000
    closing_cost_pct: 3
  # The next one.
  - action: buy_home
    person: alex
    at: {year: 2027}
    home:
      kind: home
      id: condo
      purchase_price: 200000
      expenses: {property_tax_pct: 1}
    # Saved up.
    down_payment: 50000  # a quarter
    closing_cost_pct: 1
"""


class TestTheMigration(unittest.TestCase):
    def test_the_purchase_takes_its_details_with_their_comments(self):
        moved = migrate_text(OLD)
        self.assertEqual(moved.text, NEW)
        self.assertTrue(moved.comments_kept)
        spec_of(yaml.safe_load(moved.text))
        self.assertEqual(migrate_text(NEW).changes, [])

    def test_the_text_and_the_data_agree_in_every_layout(self):
        base = yaml.safe_load(OLD)
        for events in ("kept", "empty", "none"):
            for flow in (False, None, True):
                with self.subTest(events=events, flow=flow):
                    data = copy.deepcopy(base)
                    if events != "kept":
                        data["events"] = []
                    if events == "none":
                        del data["events"]
                    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=flow)
                    self.assertEqual(yaml.safe_load(migrate_text(text, "yaml").text), migrate_data(data)[0])

    def test_a_purchase_at_the_start_is_an_event_of_the_first_month(self):
        data = yaml.safe_load(OLD)
        self.assertEqual(migrate_data(data)[0]["events"][0]["at"], {"year": 2026})
        data["meta"]["start"] = "2026-07"
        self.assertEqual(migrate_data(data)[0]["events"][0]["at"], {"year": 2026, "month": 7})

    def test_the_only_home_leaves_no_empty_list(self):
        data = yaml.safe_load(OLD)
        del data["people"][0]["housing"][0]
        self.assertNotIn("housing", migrate_data(data)[0]["people"][0])

    def test_what_was_paid_before_the_run_is_dropped_and_said(self):
        changes = {change.old: change.new for change in migrate_data(yaml.safe_load(OLD))[1]}
        for field in ("down_payment", "closing_cost_pct", "purchase"):
            self.assertIn("dropped", changes[f"people[0].housing[0].{field}"])

    def test_a_first_time_buyer_is_the_purchases(self):
        data = yaml.safe_load(OLD)
        data["events"][0]["home"]["canada"] = {"first_time_buyer": True, "municipality": "Toronto"}
        data["people"][0]["housing"][1]["canada"] = {"first_time_buyer": False}
        data["people"][0]["housing"][0]["canada"] = {"first_time_buyer": True}
        spec = migrate_data(data)[0]
        first, second = spec["events"]
        self.assertEqual((second["first_time_buyer"], second["home"]["municipality"]), (True, "Toronto"))
        self.assertIs(first["first_time_buyer"], False)
        for event in (first, second):
            self.assertNotIn("canada", event)
            self.assertNotIn("canada", event["home"])
        self.assertNotIn("canada", spec["people"][0]["housing"][0])

    def test_what_it_cannot_settle_is_an_error(self):
        line = {"kind": "heloc", "home": "house", "credit_limit": 1000, "rate_pct": 8}
        secured = yaml.safe_load(OLD)
        secured["people"][0]["debts"] = [line]
        twice = yaml.safe_load(OLD)
        twice["events"][0]["down_payment"] = 1
        for name, data, message in (("secured", secured, "secures"), ("twice", twice, "keep one")):
            with self.subTest(name), self.assertRaisesRegex(MigrationError, message):
                migrate_data(data)

    def test_an_old_field_says_where_it_went(self):
        data = yaml.safe_load(NEW)
        data["events"][1]["home"]["down_payment"] = data["events"][1].pop("down_payment")
        self.assertIn("events[1].down_payment", outdated(data) or "")


if __name__ == "__main__":
    unittest.main()
