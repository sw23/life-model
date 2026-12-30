# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A year's tax paid in December from an RRSP or a RRIF, whose own withdrawal has tax withheld.

The tax withheld is a payment toward the return the withdrawal is on, so what is paid with the return is the rest. The
hand-worked household owes only Form RC243's tax: its TFSA is 20,000 over all year, 12 x 1% x 20,000 = 2,400, and a
withdrawal of a few thousand is under the basic amounts, so it adds no income tax.
"""

import unittest
from unittest import mock

import yaml

from ..api import build
from ..countries.ca.accounts import convert
from ..countries.ca.estate import CRA
from ..ledger import FlowKind
from ..people.payment_unit import PaymentUnit
from ..tax.income import IncomeType
from .test_ca_accounts import account, built
from .test_ca_death import household
from .test_ca_first_home import take
from .test_ca_spousal import Couple

DOLLARS = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
OVER = account("tfsa", balance=20000, opening_room=-20000)


def penniless(*accounts, robins=(), end: int = 2026, **extra) -> dict:
    """Pat with ``accounts`` and Pat's spouse Robin with ``robins``, who have no money in the bank and spend none."""
    spec = household(*accounts, married=True, end=end, birth="1964-01")
    spec["events"] = []
    for person in spec["people"]:
        person["spending"] = {"amount_annual": 0, "growth_pct": 0}
        person["accounts"] = [{**person["accounts"][0], "balance": 0}, *person["accounts"][1:]]
    spec["people"][0]["age"] = 62
    spec["people"][1]["accounts"] += robins
    return {**spec, **extra}


def alone(spec: dict) -> dict:
    """``spec`` with Pat only."""
    del spec["people"][1], spec["relationships"]
    return spec


def interest(amount: float, who: str = "pat"):
    """Interest that is taxed and not in the bank any more."""

    def move(model):
        person = model.household.people[who]
        person.income.add(IncomeType.INTEREST, amount, source="interest", origin=person.bank_accounts[0])

    return move


def lived(spec: dict, moves: dict | None = None, *, fund: bool = False, checks="strict"):
    """Run ``spec``, making ``moves`` (``(year, month) -> f(model)``) as their month starts; with ``fund`` its RRSPs become
    RRIFs in February 2026, a year without a minimum."""
    model = build(yaml.safe_dump(spec), seed=1, checks=checks)
    while not model.is_finished:
        now = (model.year, model.month)
        if fund and now == (2026, 2):
            for plan in [one for one in model.registries.accounts_by_kind.get_all_items() if one.kind.code == "rrsp"]:
                convert(plan, "rrif")
        (moves or {}).get(now, lambda model: None)(model)
        model.step()
    return model


class December(unittest.TestCase):
    def received(self, model, year: int = 2026) -> float:
        """What the CRA has for ``year``: the tax withheld in it and the lines of its returns, a refund as less."""
        entries = [one for one in model.ledger.entries if one.kind == FlowKind.TAX and one.sink == CRA]
        return sum(one.amount for one in entries if one.year == year)

    def returned(self, model, year: int = 2026) -> float:
        """The tax on the returns of ``year``."""
        return sum(one.profile("CA").returns[year].total for one in model.household.people.values())

    def assert_settled(self, model, year: int = 2026) -> None:
        """The CRA has the year's tax, no more and no less, and nobody is left with a debt."""
        self.assertAlmostEqual(self.received(model, year), self.returned(model, year), places=2)
        self.assertAlmostEqual(sum(one.debt for one in model.household.people.values()), 0, places=2)

    def cash(self, model) -> float:
        return sum(bank.balance for one in model.household.people.values() for bank in one.bank_accounts)


class TestByHand(December):
    def test_what_is_withheld_is_paid_once(self):
        # 2,400 out, 240 of it withheld (10%): 2,160 reaches the bank and pays the rest. The TFSA is not touched.
        for fund in (False, True):
            for currency in ({}, {"economy": DOLLARS}):
                with self.subTest(fund=fund, multi_currency=bool(currency)):
                    spec = alone(penniless(OVER, account("rrsp", balance=50000), **currency))
                    model = lived(spec, fund=fund)
                    result = model.household.people["pat"].profile("CA").returns[2026]
                    self.assertAlmostEqual(result.total, 2400, places=2)
                    self.assertAlmostEqual(result.withheld, 240, places=2)
                    self.assertAlmostEqual(result.balance_due, 2160, places=2)
                    self.assertAlmostEqual(built(model, "rrsp").balance, 47600, places=2)
                    self.assertAlmostEqual(built(model, "tfsa").balance, 20000, places=2)
                    self.assertAlmostEqual(self.cash(model), 0, places=2)
                    self.assert_settled(model)

    def test_a_spouses_plan_pays(self):
        # The 240 withheld from Robin's withdrawal is more than Robin's tax, which is none: it comes back, and pays Pat's.
        spec = penniless(OVER, robins=[account("rrsp", balance=50000)])
        for fund in (False, True):
            with self.subTest(fund=fund):
                model = lived(spec, fund=fund)
                pat, robin = (one.profile("CA").returns[2026] for one in model.household.people.values())
                self.assertAlmostEqual(pat.balance_due, 2400, places=2)
                self.assertAlmostEqual(robin.balance_due, -240, places=2)
                self.assertAlmostEqual(built(model, "rrsp").balance, 47600, places=2)
                self.assertAlmostEqual(built(model, "tfsa").balance, 20000, places=2)
                self.assertAlmostEqual(self.cash(model), 0, places=2)
                self.assert_settled(model)

    def test_more_withheld_than_owed_comes_back(self):
        # 14,000 asked for where 2,160 is enough: 20,000 out, 30% withheld, 6,000. Everything above the tax is in the bank.
        for couple in (False, True):
            with self.subTest(couple=couple):
                spec = penniless(OVER, account("rrsp", balance=50000))
                with mock.patch.object(PaymentUnit, "_size_tax_deferred_draw", return_value=(14000, 0.0)):
                    model = lived(spec if couple else alone(spec), checks="off")
                pat = model.household.people["pat"].profile("CA").returns[2026]
                self.assertAlmostEqual(pat.withheld, 6000, places=2)
                self.assertLess(pat.balance_due, 0)
                self.assertAlmostEqual(self.cash(model), 20000 - pat.total, places=2)
                self.assert_settled(model)


class TestTheMoneyAddsUp(December):
    """80,000 of interest that is spent, so the income tax is paid from the plan."""

    def test_a_year_with_nothing_else_withheld(self):
        for fund in (False, True):
            for couple in (False, True):
                with self.subTest(fund=fund, couple=couple):
                    spec = penniless(account("rrsp", balance=200000), end=2027)
                    model = lived(spec if couple else alone(spec), {(2026, 11): interest(80000)}, fund=fund)
                    pat = model.household.people["pat"].profile("CA").returns[2026]
                    self.assertGreater(pat.withheld, 5000)
                    self.assert_settled(model)
                    self.assertAlmostEqual(built(model, "rrsp").balance_at_year_start, 200000 - pat.total, places=2)

    def test_both_spouses_owe(self):
        spec = penniless(account("rrsp", balance=200000), robins=[account("rrsp", balance=200000) | {"id": "robins"}])
        model = lived(spec, {(2026, 5): interest(60000), (2026, 6): interest(90000, "robin")})
        self.assertAlmostEqual(self.cash(model), 0, places=2)
        self.assert_settled(model)

    def test_a_year_with_other_withholding_settles_in_april(self):
        # What the withdrawal of April 2027 has withheld is toward 2027.
        spec = penniless(account("rrsp", balance=200000), end=2028)
        moves = {(2026, 3): take(3000, "rrsp"), (2026, 11): interest(80000)}
        for one in (spec, alone(penniless(account("rrsp", balance=200000), end=2028))):
            with self.subTest(people=len(one["people"])):
                model = lived(one, moves)
                pat = model.household.people["pat"].profile("CA").returns
                self.assertAlmostEqual(pat[2026].withheld, 300, places=6)
                self.assertGreater(pat[2027].withheld, 0)
                for year in (2026, 2027, 2028):
                    self.assert_settled(model, year)


class TestASpousalPlan(December):
    def test_the_withdrawal_is_sized_on_the_contributors_return(self):
        """Pat reports what Robin's plan pays above its minimum, up to the 45,000 Pat put in, at Pat's rates. The draw
        covers the tax at those rates, and no more."""
        for fund in (False, True):
            with self.subTest(fund=fund):
                couple = Couple(end=2027)
                for person in (couple.pat, couple.robin):
                    person.bank_accounts[0].balance = 0
                    person.spending.base = 0
                turn = [(2026, 3, lambda c=couple: convert(c.plan, "rrif"))] if fund else []
                pay = (2027, 11, lambda c=couple: interest(100000)(c.model))
                couple.lived((2026, 2, 45000), *turn, pay)
                pat = couple.pat.profile("CA").returns[2027]
                self.assertGreater(pat.detail.lines["T1:13000" if fund else "T1:12900"], 10000)
                self.assert_settled(couple.model, 2027)
                self.assertAlmostEqual(self.cash(couple.model), 0, places=2)


if __name__ == "__main__":
    unittest.main()
