# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A withdrawal floor is an amount of the reporting currency, and each account under it counts at its value in that currency.

One U.S. dollar is 1.40 Canadian dollars throughout, and nothing grows or earns interest. A floor of 120,000 Canadian dollars then
leaves 20,000 to draw of an account of 100,000 U.S. dollars, as of one of 140,000 Canadian dollars. The people have no income, a
bank account that starts empty, and bills of 30,000 over the year: more than what the floor leaves, so the draws stop at it.
"""

import unittest

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..account.fixed_income import FixedIncomeHolding
from ..config.financial_config import FinancialConfig
from ..model import LifeModel
from ..people.family import Family
from ..people.payment_unit import PaymentUnit
from ..people.person import Person, Spending
from ..situs import Jurisdiction
from ..tax.income import preserved_income

RATE = 1.4
BILLS = 30_000
#: What each source holds in Canadian dollars, and its floor.
HELD, FLOOR = 140_000, 120_000


def worth(amount: float, currency: str, to: str) -> float:
    if currency == to:
        return amount
    return amount * RATE if to == "CAD" else amount / RATE


class TestAFloorInTwoCurrencies(unittest.TestCase):
    def model(self, reporting: str = "CAD") -> LifeModel:
        other = "USD" if reporting == "CAD" else "CAD"
        config = FinancialConfig()
        pairs = {"USD/CAD": {"rate": RATE}}
        economy = {"inflation": 0.0, "currencies": {other: {"inflation": 0.0}}, "fx": {"pairs": pairs}}
        config.apply_scenario("two currencies", {"economy": economy})
        country = {"CAD": "CA", "USD": "US"}[reporting]
        return LifeModel(
            start_year=2026, end_year=2026, seed=1, checks="strict", config=config, default_country=country
        )

    def person(self, family: Family, name: str = "Alex", bills: float = BILLS) -> Person:
        spending = Spending(family.model, base_annual=bills)
        person = Person(family, name, 55, 50, spending, jurisdiction=Jurisdiction("CA", "ON"))
        BankAccount(person, company="Bank", balance=0, interest_pct=0)
        return person

    def hold(self, person: Person, source: str, currency: str, cad: float):
        """``cad`` Canadian dollars' worth of ``source``, in ``currency``."""
        value = worth(cad, "CAD", currency)
        if source == "brokerage":
            lots = [Lot(value=value, cost_basis=value, acquired=2010)]
            return BrokerageAccount(
                person, company=f"{currency} Fund", lots=lots, growth_pct=0, dividend_yield_pct=0, currency=currency
            )
        if source == "reserve bank":
            return BankAccount(
                person, company=f"{currency} Reserve", balance=value, interest_pct=0, reserve=True, currency=currency
            )
        reserve = source == "reserve"
        return FixedIncomeHolding(person, kind="cd", face=value, rate_pct=0, reserve=reserve, currency=currency)

    def assertStoppedAt(self, floor_cad: float, held: list) -> None:
        self.assertAlmostEqual(sum(worth(one.balance, one.currency, "CAD") for one in held), floor_cad, delta=0.05)

    def test_an_account_counts_at_its_value_in_the_reporting_currency(self):
        for source in ("brokerage", "fixed_income", "reserve", "reserve bank"):
            for currency in ("USD", "CAD"):
                for reporting in ("CAD", "USD"):
                    with self.subTest(source=source, currency=currency, reporting=reporting):
                        model = self.model(reporting)
                        floors = {source.split()[0]: worth(FLOOR, "CAD", reporting)}
                        alex = self.person(Family(model, withdrawal_floors=floors))
                        held = [self.hold(alex, source, currency, HELD)]
                        if currency == reporting == "CAD":  # keeps the second currency in the model
                            BankAccount(alex, company="Other Bank", balance=0, interest_pct=0, currency="USD")
                        model.run()
                        self.assertStoppedAt(FLOOR, held)

    def test_accounts_in_both_currencies_are_under_one_floor(self):
        """The 10,000 in the bank's currency goes first, then 10,000 Canadian dollars' worth of the other."""
        for source in ("brokerage", "fixed_income", "reserve", "reserve bank"):
            with self.subTest(source=source):
                model = self.model()
                alex = self.person(Family(model, withdrawal_floors={source.split()[0]: FLOOR}))
                cad = self.hold(alex, source, "CAD", 10_000)
                usd = self.hold(alex, source, "USD", HELD - 10_000)
                model.run()
                self.assertAlmostEqual(cad.balance, 0, delta=0.01)
                self.assertStoppedAt(FLOOR, [cad, usd])

    def test_a_floor_is_shared_between_payers_by_the_value_they_hold(self):
        """Alex and Blair hold 70,000 Canadian dollars' worth each, so each can draw 10,000 of it."""
        model = self.model()
        family = Family(model, withdrawal_floors={"brokerage": FLOOR})
        held = []
        for name, currency in (("Alex", "USD"), ("Blair", "CAD")):
            held.append(self.hold(self.person(family, name, bills=BILLS / 2), "brokerage", currency, HELD / 2))
        model.run()
        for fund in held:
            self.assertStoppedAt(FLOOR / 2, [fund])

    def test_a_previewed_redemption_stops_where_the_redemption_does(self):
        for source in ("fixed_income", "reserve"):
            with self.subTest(source=source):
                model = self.model()
                alex = self.person(Family(model, withdrawal_floors={source: FLOOR}))
                self.hold(alex, source, "CAD", 5_000)
                self.hold(alex, source, "USD", HELD - 5_000)
                unit = PaymentUnit.for_member(alex)
                with preserved_income(unit.members):
                    self.assertAlmostEqual(unit._preview_redemption(source, BILLS), HELD - FLOOR, places=6)


if __name__ == "__main__":
    unittest.main()
