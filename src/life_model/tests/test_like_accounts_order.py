# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Which of a person's like accounts the household draws or charges first does not depend on which was built first.

A model built with constructors draws the accounts of one kind lowest stated rate first (so that what is left earns the most),
then by name; one built from a household spec keeps the spec's order (by id). What goes *into* an account by default goes to
the first one built, by definition, whatever the order they are drawn in.
"""

import itertools
import unittest

import yaml

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.fixed_income import FixedIncomeHolding
from ..account.registered import RegisteredAccount
from ..api import build
from ..countries.us.agents.job401k import Job401kAccount
from ..countries.us.agents.roth_ira import RothIRA
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..debt.credit_card import CreditCard, PaymentStrategy
from ..jurisdiction import Jurisdiction
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..work.job import Job, Salary
from ..work.stock import StockPlan


def household(*, spending=60000, age=70, years=9, retirement_age=60, country=None):
    model = LifeModel(start_year=2026, end_year=2025 + years, seed=1, checks="strict", default_country=country)
    budget = Spending(model, base_annual=spending)
    place = {} if country is None else {"jurisdiction": Jurisdiction(country, "ON")}
    person = Person(Family(model), "Sam", age=age, retirement_age=retirement_age, spending=budget, **place)
    BankAccount(person, balance=5000, interest_pct=0)
    return model, person


class TestLikeAccountsOrder(unittest.TestCase):
    def check(self, steps, **details) -> list:
        """The household built with ``steps`` (each given the person) in every order: identical frames. Returns the models."""
        models, frames = [], []
        for order in itertools.permutations(steps):
            model, person = household(**details)
            for step in order:
                step(person)
            frames.append(model.run().model_frame)
            models.append(model)
        for frame in frames[1:]:
            self.assertEqual(list(frame.columns), list(frames[0].columns))
            for column in frame.columns:
                for year, (one, other) in enumerate(zip(frames[0][column], frame[column], strict=True)):
                    self.assertAlmostEqual(float(one), float(other), delta=0.005, msg=(column, year))
        return models

    def test_two_iras_with_different_growth(self):
        """The one that grows less is spent first."""
        models = self.check(
            [
                lambda p: TraditionalIRA(p, balance=300000, growth_pct=5),
                lambda p: TraditionalIRA(p, balance=300000, growth_pct=2),
            ],
            years=5,
        )
        for model in models:
            (fast,) = [a for a in model.agents if isinstance(a, TraditionalIRA) and a.growth_rate == 5]
            (slow,) = [a for a in model.agents if isinstance(a, TraditionalIRA) and a.growth_rate == 2]
            self.assertLess(slow.balance, 50000)
            self.assertGreater(fast.balance, 300000)

    def test_accounts_of_each_kind(self):
        kinds = {
            "Roth IRAs": [lambda p, g=g: RothIRA(p, balance=150000, growth_pct=g) for g in (6, 1, None)],
            "401(k)s": [
                lambda p, g=g: Job401kAccount(owner=p, pretax_balance=150000, roth_balance=40000, growth_pct=g)
                for g in (6, 1)
            ],
            "funds that differ in their lots": [
                lambda p, c=c: BrokerageAccount(
                    p, company="Broker", lots=[Lot(value=200000, cost_basis=c, acquired=2010)], growth_pct=4
                )
                for c in (20000, 190000)
            ],
            "funds that follow the economy": [
                lambda p, w=w: BrokerageAccount(p, company="Broker", balance=200000, allocation=w)
                for w in ({"equity": 100}, {"bond": 100})
            ],
            "reserves": [
                lambda p, r=r: BankAccount(p, company="Savings", balance=150000, interest_pct=r, reserve=True)
                for r in (4, 1)
            ],
        }
        for name, steps in kinds.items():
            with self.subTest(name):
                self.check(steps)

    def test_a_reserve_that_follows_the_economy(self):
        """It is drawn by what it earns (3% here), so one that pays less goes first and one that pays more stays."""
        for rate, first in ((4.5, "Economy"), (1, "Stated")):
            for order in ((rate, None), (None, rate)):
                with self.subTest(order=order):
                    model, person = household(years=1)
                    BankAccount(
                        person,
                        company="Stated" if order[0] else "Economy",
                        balance=60000,
                        interest_pct=order[0],
                        reserve=True,
                    )
                    BankAccount(
                        person,
                        company="Stated" if order[1] else "Economy",
                        balance=60000,
                        interest_pct=order[1],
                        reserve=True,
                    )
                    model.run()
                    left = {bank.company: bank.balance for bank in person.bank_accounts if bank.reserve}
                    self.assertLess(left.pop(first), 10000)
                    self.assertGreater(left.popitem()[1], 60000)

    def test_holdings_of_one_maturity_and_name(self):
        self.check(
            [
                lambda p, r=r, m=m: FixedIncomeHolding(
                    p,
                    kind="cd",
                    face=120000,
                    rate_pct=r,
                    maturity="2040-06",
                    early_withdrawal_penalty_months=m,
                    reserve=False,
                )
                for r, m in ((5, 3), (2, 12), (2, 0))
            ],
            years=5,
        )

    def test_cards_that_take_a_share_of_the_spending(self):
        self.check(
            [
                lambda p: CreditCard(p, name="a", balance=0, credit_limit=5000, rate_pct=20, spending_charge_pct=40),
                lambda p: CreditCard(
                    p,
                    name="b",
                    balance=0,
                    credit_limit=5000,
                    rate_pct=20,
                    payment_strategy=PaymentStrategy.FULL_BALANCE,
                    spending_charge_pct=70,
                ),
                lambda p: Job(p, company="Example Co", role="Clerk", salary=Salary(p.model, base_annual=120000)),
            ],
            age=40,
            retirement_age=65,
        )

    def test_a_canadian_with_two_rrsps(self):
        self.check(
            [
                lambda p, g=g, b=b: RegisteredAccount(p, "rrsp", country="CA", balance=b, growth_pct=g)
                for g, b in ((6, 200000), (1, 150000))
            ],
            country="CA",
            age=62,
        )

    def test_two_that_an_heir_inherits(self):
        """What the heir gets keeps an order of its own, and is drawn after the heir's like accounts."""

        def parent(p):
            budget = Spending(p.model, base_annual=20000)
            old = Person(p.family, "Pat", age=85, retirement_age=60, spending=budget)
            BankAccount(old, balance=50000, interest_pct=0)
            for growth in self.growths:
                BrokerageAccount(old, company="Broker", balance=100000, growth_pct=growth)
            LifeEvents(p.model, [LifeEvent(2027, "die", old.die)])

        found = []
        for self.growths in ((6, 1), (1, 6)):
            model, person = household()
            parent(person)
            found.append(list(model.run().model_frame["Net Worth"]))
        for one, other in zip(*found, strict=True):
            self.assertAlmostEqual(one, other, delta=0.005)

    def test_what_is_paid_in_goes_to_the_first_one_built(self):
        for growths in ((6, 1), (1, 6)):
            model, person = household(age=40, retirement_age=65, spending=20000, years=2)
            job = Job(person, company="Example Co", role="Clerk", salary=Salary(model, base_annual=120000))
            StockPlan(job, signon_value=40000, refresher_value=0, disposition="hold")
            funds = [BrokerageAccount(person, company="Broker", balance=1000, growth_pct=g) for g in growths]
            model.run()
            self.assertGreater(funds[0].balance, 5000, growths)
            self.assertLess(funds[1].balance, 1500, growths)

    def test_the_lists_of_a_person_and_the_first_one_built(self):
        """Once the model runs, a person's lists are in the order of the draws; the registry still knows the first built."""
        model, person = household(years=1)
        built = [TraditionalIRA(person, balance=1000, growth_pct=growth) for growth in (9, None, 2)]
        self.assertIs(person.traditional_iras[0], built[0])
        model.step()
        self.assertEqual(person.traditional_iras, [built[2], built[0], built[1]])
        self.assertIs(model.registries.traditional_iras.first(person), built[0])

    def test_a_spec_keeps_its_own_order(self):
        """Two IRAs without ids of their own order go by id, whatever they grow at."""
        for growths in ((5, 2), (2, 5)):
            spec = {
                "meta": {"name": "two", "start_year": 2026, "end_year": 2027},
                "people": [
                    {
                        "id": "sam",
                        "name": "Sam",
                        "birth": "1955-01",
                        "age": 71,
                        "retirement_age": 60,
                        "residency": [{"country": "US", "state": "TX"}],
                        "spending": {"amount_annual": 60000},
                        "accounts": [
                            {"kind": "bank", "balance": 1000, "interest_pct": 0},
                            {"kind": "traditional_ira", "id": "one", "balance": 300000, "growth_pct": growths[0]},
                            {"kind": "traditional_ira", "id": "two", "balance": 300000, "growth_pct": growths[1]},
                        ],
                    }
                ],
            }
            model = build(yaml.safe_dump(spec), seed=1, checks="off")
            model.run()
            one, two = (model.household.items[key] for key in ("one", "two"))
            self.assertLess(one.balance, 200000)
            self.assertGreater(two.balance, 300000)

    def test_a_spec_keeps_its_own_order_after_a_death(self):
        """Two CDs of one maturity and name go by id, the inherited one of the spouse listed first before the survivor's
        own."""

        def person(name, rate, **more):
            return {
                "id": name.lower(),
                "name": name,
                "birth": "1954-01",
                "age": 72,
                "retirement_age": 60,
                "residency": [{"country": "US", "state": "TX"}],
                "spending": {"amount_annual": 12000, "growth_pct": 0},
                "accounts": [
                    {"kind": "bank", "id": f"bank_{name.lower()}", "balance": 3000, "interest_pct": 0},
                    {
                        "kind": "fixed_income",
                        "id": f"cd_{name.lower()}",
                        "instrument": "cd",
                        "face": 40000,
                        "rate_pct": rate,
                        "maturity": "2032-06",
                    },
                ],
                **more,
            }

        for rates in ((5, 1), (1, 5)):
            spec = {
                "spec_version": 2,
                "meta": {"name": "two", "start_year": 2026, "end_year": 2028},
                "people": [person("Pat", rates[0], mortality="fixed_age", death_age=73), person("Robin", rates[1])],
                "relationships": {"marriages": [{"spouses": ["pat", "robin"]}]},
            }
            model = build(yaml.safe_dump(spec), seed=1, checks="off")
            model.checks = "strict"
            model.run()
            pats, robins = (model.household.items[key] for key in ("cd_pat", "cd_robin"))
            self.assertIs(pats.person, robins.person)
            self.assertLess(pats.redeemable, 30000, rates)
            self.assertGreater(robins.redeemable, 39000, rates)

    def test_an_account_removed_before_the_first_month(self):
        model, person = household(years=2)
        funds = [
            BrokerageAccount(person, company=name, balance=balance, growth_pct=growth)
            for name, balance, growth in (("Zinc", 1, 5), ("Amber", 300000, 1), ("Birch", 300000, 3))
        ]
        funds[0].remove()
        model.run()
        self.assertLess(funds[1].balance, 250000)
        self.assertGreater(funds[2].balance, 300000)


if __name__ == "__main__":
    unittest.main()
