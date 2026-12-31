# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple on separate returns who each hold the title of a joint brokerage account and pay from one joint bank account: each
raises in December what their own tax needs, and leaves the other only the cash that is already in the shared account.

The couple are Alex and Blair, in New York and in their fifties, with no income but the gains on what they sell, so half of a
joint account's gain is each one's whole income. Every household is built with either of them first, and strict checks refuse cash
left in the bank after a sale.
"""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..countries.us.agents.traditional_ira import TraditionalIRA
from ..countries.us.tax.federal import FilingStatus
from ..model import EventKind, LifeModel
from ..people.family import Family
from ..people.person import Person, Spending

START = 2026


class Couple:
    """The household run, with ``spending`` a year, ``banks`` (``(company, owner, balance, joint)``), a joint fund titled to
    each (``funds``: value and cost) and an IRA of 300,000 for Alex."""

    def __init__(self, first: str, *, spending: dict, banks: list, funds: dict, years: int = 1):
        self.model = LifeModel(start_year=START, end_year=START + years - 1, checks="strict")
        family = Family(self.model)
        order = ["Alex", "Blair"] if first == "Alex" else ["Blair", "Alex"]
        self.people = {}
        for name in order:
            budget = Spending(self.model, base_annual=spending[name])
            age = {"Alex": 55, "Blair": 54}[name]
            self.people[name] = Person(family, name, age=age, retirement_age=50, spending=budget, state="NY")
        self.people[order[0]].get_married(self.people[order[1]])
        for person in self.people.values():
            person.filing_status = FilingStatus.MARRIED_FILING_SEPARATELY
        self.banks = []
        for company, owner, balance, joint in sorted(banks, key=lambda bank: order.index(bank[1])):
            shared = {"joint_owner": self.spouse(owner)} if joint else {}
            self.banks.append(
                BankAccount(self.people[owner], company=company, balance=balance, interest_pct=0, **shared)
            )
        self.funds = {}
        for name in order:
            value, cost = funds[name]
            self.funds[name] = BrokerageAccount(
                self.people[name],
                company=f"{name} Brokerage",
                lots=[Lot(value=value, cost_basis=cost, acquired=2010)],
                growth_pct=0,
                dividend_yield_pct=0,
                joint_owner=self.spouse(name),
            )
        self.ira = TraditionalIRA(self.people["Alex"], balance=300000, growth_pct=0)
        self.result = self.model.run()
        self.cost = {name: cost / value for name, (value, cost) in funds.items()}
        self.start = {name: value for name, (value, _) in funds.items()}
        self.needs = sum(spending.values()) * years - sum(balance for _, _, balance, _ in banks)

    def spouse(self, name: str) -> Person:
        return self.people["Blair" if name == "Alex" else "Alex"]

    def returns(self, year: int) -> dict:
        names = {person.unique_id: name for name, person in self.people.items()}
        return {names[one.unit_id]: one for one in self.result.tax_returns.for_year(year)}

    @property
    def sold(self) -> dict:
        return {name: self.start[name] - fund.balance for name, fund in self.funds.items()}


class TestASharedBankAccount(unittest.TestCase):
    def check(self, couple: Couple, years: int = 1) -> None:
        """The two returns are the same, the IRA is whole, and what was sold is what the bills and the taxes needed."""
        self.assertEqual([one for one in couple.model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])
        self.assertEqual(couple.ira.balance, 300000)
        taxes = 0.0
        income = 0.0
        for year in range(START, START + years):
            alex, blair = (couple.returns(year)[name] for name in ("Alex", "Blair"))
            self.assertAlmostEqual(alex.agi, blair.agi, delta=0.02, msg=year)
            self.assertAlmostEqual(alex.total_tax, blair.total_tax, delta=0.02, msg=year)
            taxes += alex.total_tax + blair.total_tax
            income += alex.agi + blair.agi
        self.assertAlmostEqual(sum(couple.sold.values()), couple.needs + taxes, delta=0.05)
        self.assertAlmostEqual(
            income, sum(sold * (1 - couple.cost[name]) for name, sold in couple.sold.items()), delta=0.05
        )
        self.assertLess(sum(bank.balance for bank in couple.banks), 0.05)

    def ran(self, **household) -> dict:
        """The household built with either of them first."""
        return {first: Couple(first, **household) for first in ("Alex", "Blair")}

    def test_a_small_fund_beside_an_ira(self):
        """Alex's fund covers Alex's bills and tax, but not Blair's tax as well: Blair's own fund pays that, not Alex's IRA."""
        couples = self.ran(
            spending={"Alex": 60000, "Blair": 120000},
            banks=[("Joint Bank", "Alex", 1000, True)],
            funds={"Alex": (68000, 10000), "Blair": (900000, 100000)},
        )
        for first, couple in couples.items():
            with self.subTest(first=first):
                self.check(couple)
                self.assertGreater(couple.funds["Alex"].balance, 0)

    def test_what_one_raises_for_the_other_is_where_both_can_use_it(self):
        """Blair holds the title of the joint bank account, and Alex has another of their own, which Blair cannot pay from."""
        couples = self.ran(
            spending={"Alex": 180000, "Blair": 60000},
            banks=[("Own Bank", "Alex", 1000, False), ("Joint Bank", "Blair", 1000, True)],
            funds={"Alex": (900000, 100000), "Blair": (300000, 30000)},
        )
        for first, couple in couples.items():
            with self.subTest(first=first):
                self.check(couple)

    def test_the_own_bank_account_pays_before_the_shared_one(self):
        """Alex holds the title of the joint bank account, and Blair has another of their own: Blair's tax is paid from that,
        so the cash Alex raised in the joint one is still there for Alex's."""
        couples = self.ran(
            spending={"Alex": 60000, "Blair": 180000},
            banks=[("Alex Bank", "Alex", 1000, True), ("Blair Bank", "Blair", 1000, False)],
            funds={"Alex": (300000, 30000), "Blair": (900000, 100000)},
            years=3,
        )
        for first, couple in couples.items():
            with self.subTest(first=first):
                self.check(couple, years=3)

    def test_a_joint_bank_account_and_one_of_each_ones_own(self):
        """Nothing depends on who was built first. (The joint account is empty at the start: a month's bills of whoever is
        built first take the cash in it.)"""
        couples = self.ran(
            spending={"Alex": 60000, "Blair": 120000},
            banks=[
                ("Joint Bank", "Alex", 0, True),
                ("Alex Bank", "Alex", 500, False),
                ("Blair Bank", "Blair", 700, False),
            ],
            funds={"Alex": (175000, 10000), "Blair": (900000, 100000)},
            years=2,
        )
        for first, couple in couples.items():
            with self.subTest(first=first):
                self.check(couple, years=2)
        frames = [couple.model.datacollector.get_model_vars_dataframe() for couple in couples.values()]
        for column in frames[0].columns:
            for one, other in zip(frames[0][column], frames[1][column], strict=True):
                self.assertAlmostEqual(one, other, delta=0.02, msg=column)


if __name__ == "__main__":
    unittest.main()
