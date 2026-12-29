# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The order a taxable account's lots are sold in: 26 CFR 1.1012-1(c)(1)(i), a sale that does not name its lots "is
charged against the earliest lot the taxpayer purchased or acquired to determine the basis and holding period". And what
the yearly rebalancing of an allocation does to those lots: nothing."""

import unittest
from typing import ClassVar

from .. import api
from ..account.brokerage import BrokerageAccount, Lot, TaxLot
from ..lifeevents import LifeEvent, LifeEvents
from ..model import LifeModel
from ..people.family import Family
from ..people.person import Person, Spending
from ..spec import dumps, spec_from_model
from ..spec.builder import canonical
from .spec_helpers import spec_of


def _lot(value, cost_basis, year=None, month=None):
    lot = {"value": value, "cost_basis": cost_basis}
    if year is not None:
        lot["acquired_year"] = year
    if month is not None:
        lot["acquired_month"] = month
    return lot


#: Bought in February 2025 for $9,000 and in November 2025 for $6,000, each worth $10,000 at the start of 2026.
FEBRUARY, NOVEMBER = _lot(10_000, 9_000, 2025, 2), _lot(10_000, 6_000, 2025, 11)


def _spec(*brokerages, start="2026-01", years=1, **economy):
    first = int(start[:4])
    accounts = [{"kind": "bank", "balance": 100_000, "interest_pct": 0}]
    accounts += [{"kind": "brokerage", "dividend_yield_pct": 0, **account} for account in brokerages]
    person = {"id": "pat", "name": "Pat", "age": 45, "retirement_age": 40, "spending": {"amount_annual": 0}}
    meta = {"name": "x", "start_year": first, "end_year": first + years - 1, "default_state": "FL"}
    if not start.endswith("-01"):
        meta["start"] = start
    return {
        "meta": meta,
        "economy": {"mode": "fixed", "equity_return_pct": 0, **economy},
        "people": [{**person, "accounts": accounts}],
    }


def _model(*brokerages, **meta):
    return api.build(_spec(*brokerages, **meta), checks="off")


def _account(model, name="stocks"):
    return model.household.items[name]


def _bought(account):
    return [(lot.acquired_year, lot.acquired_month, lot.cost_basis) for lot in account.lots]


def _person():
    model = LifeModel(start_year=2026, end_year=2027)
    return Person(Family(model), "Sam", age=45, retirement_age=40, spending=Spending(model, 0))


class TestASaleTakesTheEarliestLot(unittest.TestCase):
    def test_two_lots_of_one_year(self):
        # Sold in June 2026: 8,000 of February's 10,000, whose basis is 7,200, held 16 months.
        for lots in ([FEBRUARY, NOVEMBER], [NOVEMBER, FEBRUARY]):
            with self.subTest(first=lots[0]["acquired_month"]):
                model = _model({"id": "stocks", "lots": lots})
                LifeEvents(model, [LifeEvent(2026, "sell", _account(model).withdraw, 8_000, month=6)])
                filed = model.run().tax_returns[2026]
                self.assertAlmostEqual(filed.short_term_gains_realized, 0)
                self.assertAlmostEqual(filed.long_term_gains_realized, 800)

    def test_equal_monthly_purchases(self):
        # $1,000 a month in 2025, each up 2% for every month since. $6,000 sold in June 2026 is January's to May's:
        # 1,240 + 1,220 + 1,200 + 1,180 + 1,160 = 6,000, a gain of 1,000, each held more than a year.
        lots = [_lot(1_000 + 20 * (13 - month), 1_000, 2025, month) for month in range(1, 13)]
        model = _model({"id": "stocks", "lots": lots})
        LifeEvents(model, [LifeEvent(2026, "sell", _account(model).withdraw, 6_000, month=6)])
        filed = model.run().tax_returns[2026]
        self.assertAlmostEqual(filed.short_term_gains_realized, 0)
        self.assertAlmostEqual(filed.long_term_gains_realized, 1_000)

    def test_the_class_orders_the_lots_it_is_given(self):
        for lots in (
            [Lot(10_000, 6_000, "2025-11"), Lot(10_000, 9_000, "2011-02")],
            [(10_000, 6_000, "2025-11"), (10_000, 9_000, 2011)],
            [TaxLot(10_000, 6_000, 2025, 11), TaxLot(10_000, 9_000, 2011, 2)],
        ):
            with self.subTest(lots=type(lots[0]).__name__):
                account = BrokerageAccount(_person(), lots=lots)
                self.assertEqual(account.preview_gain(8_000), (800, 0))
                self.assertEqual(account.sell(8_000), (8_000, 800, 0))

    def test_the_preview_is_the_sale(self):
        lots = [FEBRUARY, NOVEMBER, _lot(5_000, 1_000, 2024, 12), _lot(5_000, 4_000, 2026, 1)]
        for amount in (3_000, 12_000, 21_000, 30_000):
            with self.subTest(amount=amount):
                account = _account(_model({"id": "stocks", "lots": lots}))
                preview = account.preview_gain(amount)
                self.assertEqual(account.sell(amount), (amount, *preview))

    def test_lots_of_one_month_keep_the_statement_s_order(self):
        lots = [_lot(1_000, basis, 2025, 3) for basis in (900, 300, 600)]
        self.assertEqual([b for _, _, b in _bought(_account(_model({"id": "stocks", "lots": lots})))], [900, 300, 600])
        account = BrokerageAccount(_person(), lots=[Lot(1_000, basis, "2025-03") for basis in (900, 300, 600)])
        self.assertEqual([b for _, _, b in _bought(account)], [900, 300, 600])


class TestTheDefaultMonth(unittest.TestCase):
    def test_january_of_an_earlier_year_and_the_first_month_of_the_run(self):
        lots = [
            _lot(1_000, 1),  # the first simulated month, June 2026
            _lot(1_000, 2, 2026, 3),
            _lot(1_000, 3, 2026),  # June 2026 too, after the one listed before it
            _lot(1_000, 4, 2025, 2),
            _lot(1_000, 5, 2025),  # January 2025
        ]
        account = _account(_model({"id": "stocks", "lots": lots}, start="2026-06"))
        self.assertEqual(_bought(account), [(2025, 1, 5), (2025, 2, 4), (2026, 3, 2), (2026, 6, 1), (2026, 6, 3)])

    def test_a_month_alone_is_in_the_start_year(self):
        account = _account(_model({"id": "stocks", "lots": [_lot(1_000, 1), _lot(1_000, 2, month=3)]}, start="2026-06"))
        self.assertEqual(_bought(account), [(2026, 3, 2), (2026, 6, 1)])


class TestLotsThatArriveOrMove(unittest.TestCase):
    def test_an_older_lot_goes_before_newer_ones(self):
        account = BrokerageAccount(_person(), lots=[Lot(1_000, 500, "2020-05"), Lot(1_000, 700, "2025-05")])
        account.deposit(100)
        account.deposit_with_basis(1_000, 600, acquired_year=2023, acquired_month=8)
        account.deposit(200)
        self.assertEqual([b for _, _, b in _bought(account)], [500, 600, 700, 100, 200])

    def test_a_joint_account_keeps_the_order_at_a_death(self):
        # Half of each lot's basis moves to its value; the lots stay as old as they were.
        model = LifeModel(start_year=2026, end_year=2027)
        family = Family(model)
        ann, bob = (Person(family, n, age=70, retirement_age=65, spending=Spending(model, 0)) for n in ("Ann", "Bob"))
        ann.get_married(bob)
        lots = [Lot(10_000, 6_000, "2025-11"), Lot(10_000, 9_000, "2025-02")]
        account = BrokerageAccount(ann, lots=lots, joint_owner=bob, community_property=False)
        ann.die()
        self.assertIs(account.person, bob)
        self.assertEqual(_bought(account), [(2025, 2, 9_500), (2025, 11, 8_000)])

    def test_the_spec_round_trips(self):
        lots = [NOVEMBER, _lot(1_000, 900, 2025, 3), _lot(1_000, 300, 2025, 3), FEBRUARY, _lot(5_000, 100, 2024)]
        data = _spec({"id": "stocks", "lots": lots})
        del data["economy"]
        found = spec_from_model(api.build(data, checks="off"))
        self.assertEqual(dumps(found), dumps(canonical(spec_of(data))))
        stocks = next(a for a in found.people[0].accounts if a.kind == "brokerage")
        self.assertEqual([lot.cost_basis for lot in stocks.lots], [100, 9_000, 900, 300, 6_000])

    def test_a_household_extracted_during_a_run_keeps_the_order(self):
        # A deposit of $500 and the $10 paid in after it, in one month, stay in that order.
        model = _model({"id": "stocks", "lots": [NOVEMBER, FEBRUARY]}, years=2)
        account = _account(model)
        for amount in (500, 10):
            account.deposit(amount)
        for _ in range(12):
            model.step()
        again = api.build(
            spec_from_model(model).model_dump(mode="json", by_alias=True, exclude_none=True), checks="off"
        )
        self.assertEqual(_bought(_account(again)), _bought(account))
        self.assertEqual([basis for _, _, basis in _bought(account)], [9_000, 6_000, 500, 10])


class TestRebalancingATaxableAccount(unittest.TestCase):
    """The documented way to enter funds: one account is one balanced fund, one account per fund taxes each."""

    PATHS: ClassVar[dict] = {"equity_return_pct": {2026: 20}, "bond_return_pct": {2026: 0, 2027: 0}}

    def _model(self, *accounts):
        return _model(*accounts, years=2, mode="path", paths=self.PATHS)

    def test_one_account_is_rebalanced_without_a_gain(self):
        # $600,000 of stocks up 20% is 720,000 of 1,120,000. Back at 60%, with nothing sold.
        allocation = {"equity": 60, "bond": 40}
        lots = [_lot(1_000_000, 400_000, 2012)]
        model = self._model({"id": "mix", "allocation_pct": allocation, "lots": lots})
        result = model.run()
        account = _account(model, "mix")
        self.assertAlmostEqual(account.balance, 1_120_000, places=2)
        self.assertAlmostEqual(account.cost_basis, 400_000)
        self.assertEqual(result.tax_returns[2026].long_term_gains_realized, 0)

    def test_one_account_per_fund_taxes_the_fund_that_is_sold(self):
        # 48,000 of the stocks sold: their basis is 240,000 of 720,000, so the gain is 48,000 x 2/3 = 32,000.
        model = self._model(
            {"id": "stocks", "allocation_pct": {"equity": 100}, "lots": [_lot(600_000, 240_000, 2012)]},
            {"id": "bonds", "allocation_pct": {"bond": 100}, "lots": [_lot(400_000, 160_000, 2012)]},
        )
        stocks, bonds = _account(model, "stocks"), _account(model, "bonds")
        LifeEvents(model, [LifeEvent(2027, "sell", stocks.withdraw, 48_000, month=1)])
        result = model.run()
        self.assertEqual(result.tax_returns[2026].long_term_gains_realized, 0)
        self.assertAlmostEqual(result.tax_returns[2027].long_term_gains_realized, 32_000, places=2)
        # Nothing moved between the two.
        self.assertAlmostEqual(stocks.balance, 672_000, places=2)
        self.assertAlmostEqual(bonds.balance, 400_000, places=2)


if __name__ == "__main__":
    unittest.main()
