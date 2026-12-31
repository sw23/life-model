# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The December sale that pays the year's tax is sized on the gain the tax system will book: in Canada the average cost's, half
each for a couple's joint account, not the gain of the engine's first lots. The gain is on the accounts the sale takes, in the order
and the amounts it takes them: those in the bank's currency first, and of any other what converts into the money still wanted."""

import unittest

import yaml

from ..api import build
from ..model import EventKind
from .test_ca_acb import BANK, fund
from .test_ca_first_home import saver

#: 300,000 that cost 300,000 and 300,000 that cost 10,000: the average cost is 51.7%.
NEW = {"value": 300000, "cost_basis": 300000, "acquired_month": 1}
OLD = {"value": 300000, "cost_basis": 10000, "acquired_month": 1}


class TestTheDecemberSale(unittest.TestCase):
    def ran(self, *lots, joint: bool = False):
        spec = saver(fund("fund", 0, 0, joint=joint) | {"lots": list(lots)}, birth="1970-03")
        (pat,) = spec["people"]
        pat["accounts"][0] = {**BANK, "balance": 1000}
        pat["spending"]["amount_annual"] = 200000
        if joint:
            robin = {**pat, "id": "robin", "name": "Robin", "accounts": [{**BANK, "id": "savings", "balance": 0}]}
            spec["people"].append({**robin, "spending": {"amount_annual": 0, "growth_pct": 0}})
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        # Strict checks refuse cash left in the bank after a sale.
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        return model

    def test_it_raises_the_tax_and_no_more(self):
        first = (OLD | {"acquired_year": 2010}, NEW | {"acquired_year": 2020})
        last = (NEW | {"acquired_year": 2010}, OLD | {"acquired_year": 2020})
        for lots in (first, last):
            for joint in (False, True):
                with self.subTest(first_lot_cost=lots[0]["cost_basis"], joint=joint):
                    model = self.ran(*lots, joint=joint)
                    owed = [one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT]
                    self.assertEqual(owed, [])
                    self.assertLess(sum(bank.balance for bank in model.registries.bank_accounts.get_all_items()), 1)


class TestInTwoCurrencies(unittest.TestCase):
    """One U.S. dollar is 1.40 Canadian dollars, and the bank account is in Canadian dollars."""

    def held(self, key: str, currency: str, value: float, cost: float) -> dict:
        lot = {"value": value, "cost_basis": cost, "acquired_year": 2010, "acquired_month": 1}
        return fund(key, 0, 0, currency=currency, dividend_yield_pct=0) | {"lots": [lot]}

    def ran(self, *accounts, spouses=None, spending: float = 200000, bank: str = "CAD", cost_pct: float = 0):
        spec = saver(*accounts, birth="1970-03")
        (pat,) = spec["people"]
        pat["accounts"][0] = {**BANK, "balance": 1000}
        pat["spending"]["amount_annual"] = spending
        if spouses is not None:
            robin = {
                **pat,
                "id": "robin",
                "name": "Robin",
                "accounts": [{**BANK, "id": "savings", "balance": 0}, *spouses],
            }
            spec["people"].append({**robin, "spending": {"amount_annual": 0, "growth_pct": 0}})
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
            robin["accounts"][0]["currency"] = bank
        pat["accounts"][0]["currency"] = bank
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"cost_pct": cost_pct, "pairs": {"USD/CAD": {"rate": 1.4}}}}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        model.run()
        return model

    def assertRaisedTheTaxAndNoMore(self, model):
        self.assertEqual([one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])
        self.assertLess(sum(bank.balance for bank in model.registries.bank_accounts.get_all_items()), 1)

    def gain(self, model, who: str = "pat") -> float:
        return model.household.people[who].profile("CA").returns[2026].detail.lines.get("T1:12700", 0.0)

    def test_an_account_in_us_dollars_is_sold_as_one_in_canadian_dollars(self):
        """The gain is five sixths of what is sold in either, so the sale and the return are the same."""
        there = self.ran(self.held("fund", "USD", 600000, 100000))
        here = self.ran(self.held("fund", "CAD", 600000, 100000))
        for model in (there, here):
            self.assertRaisedTheTaxAndNoMore(model)
            self.assertAlmostEqual(self.gain(model), 90695.15, places=2)

    def test_accounts_in_both_currencies(self):
        """The Canadian-dollar account is sold first, whichever is listed first. The one of 400,000 pays the year and its
        tax, the one of 200,000 runs out before December."""
        for value in (400000, 200000):
            for usd_cost, cad_cost in ((20000, 0.625), (390000, 0.125), (600000, 0.08)):
                for usd, cad in (("a", "z"), ("z", "a")):
                    with self.subTest(cad_value=value, usd_cost=usd_cost, first=min(usd, cad)):
                        model = self.ran(
                            self.held(usd, "USD", 400000, usd_cost),
                            self.held(cad, "CAD", value, value * cad_cost),
                            spending=250000,
                        )
                        self.assertRaisedTheTaxAndNoMore(model)

    def test_the_last_us_dollars_are_worth_their_canadian_dollars(self):
        """14,217 USD are left for 19,908 CAD of tax and a little more: enough, though the number is smaller."""
        model = self.ran(self.held("fund", "USD", 160000, 20000))
        self.assertRaisedTheTaxAndNoMore(model)
        self.assertGreater(model.household.items["fund"].balance, 0)

    def test_spouses_with_us_dollar_accounts(self):
        """Pat's last U.S. dollars pay more of the tax than their number, and Robin's account the rest of it."""
        for value in (300000, 156000, 150000, 146000):
            for cost in (10000, 600000):
                with self.subTest(pats=value, robins_cost=cost):
                    model = self.ran(
                        self.held("u", "USD", value, 20000), spouses=(self.held("v", "USD", 300000, cost),)
                    )
                    self.assertRaisedTheTaxAndNoMore(model)

    def test_spouses_whose_banks_are_in_us_dollars(self):
        for fund_currency, value in (("USD", 153000), ("CAD", 215000)):
            with self.subTest(pats_fund=fund_currency):
                mine = self.held("u", fund_currency, value, 20000)
                model = self.ran(mine, spouses=(self.held("v", "USD", 300000, 10000),), bank="USD")
                self.assertRaisedTheTaxAndNoMore(model)

    def test_an_exchange_that_costs_something(self):
        """A percent of every exchange is lost, so more is sold for the same tax."""
        robins = self.held("v", "USD", 300000, 10000)
        for value, spouses in ((160000, None), (154000, (robins,))):
            with self.subTest(pats=value):
                model = self.ran(self.held("u", "USD", value, 20000), spouses=spouses, cost_pct=1)
                self.assertRaisedTheTaxAndNoMore(model)


class TestAUSReturnInTwoCurrencies(unittest.TestCase):
    """A return whose gain is that of the engine's first lots, with a bank account in U.S. dollars: an account in Canadian
    dollars (1.40 for one U.S. dollar) is sold as the same account in U.S. dollars is."""

    #: ``(value, cost)`` in U.S. dollars, the first bought first: 150,000 with a large gain, then 500,000 at a loss.
    LOTS = ((150000, 7500), (500000, 1000000))

    def held(self, key: str, currency: str, lots) -> dict:
        rate = 1.4 if currency == "CAD" else 1
        bought = [
            {"value": value * rate, "cost_basis": cost * rate, "acquired_year": 2010 + 5 * i, "acquired_month": 1}
            for i, (value, cost) in enumerate(lots)
        ]
        return fund(key, 0, 0, currency=currency, dividend_yield_pct=0) | {"lots": bought}

    def ran(self, *accounts, spouses=(), spending: float):
        place = [{"country": "US", "state": "NY"}]
        cash = {**BANK, "balance": 1000, "currency": "USD"}
        pat = {"id": "pat", "name": "Pat", "birth": "1970-03", "age": 55, "retirement_age": 50, "residency": place}
        people = [{**pat, "spending": {"amount_annual": spending, "growth_pct": 0}, "accounts": [cash, *accounts]}]
        spec = {
            "meta": {
                "name": "two currencies",
                "start_year": 2026,
                "end_year": 2026,
                "default_country": "US",
                "accepted_warnings": ["zero_growth", "fixed_growth", "cash_not_invested"],
            },
            "people": people,
            "economy": {"currencies": {"CAD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.4}}}},
        }
        if spouses:
            savings = {**cash, "id": "savings", "balance": 0}
            robin = {**pat, "id": "robin", "name": "Robin", "accounts": [savings, *spouses]}
            people.append({**robin, "spending": {"amount_annual": 0, "growth_pct": 0}})
            spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        result = model.run()
        self.assertEqual([one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])
        self.assertLess(sum(bank.balance for bank in model.registries.bank_accounts.get_all_items()), 0.05)
        (filed,) = result.tax_returns.for_year(2026)
        return filed

    def assertSameReturn(self, one, other):
        self.assertAlmostEqual(one.agi, other.agi, delta=0.05)
        self.assertAlmostEqual(one.total_tax, other.total_tax, delta=0.05)

    def test_the_sale_reaches_a_second_lot(self):
        there = self.ran(self.held("fund", "CAD", self.LOTS), spending=135000)
        here = self.ran(self.held("fund", "USD", self.LOTS), spending=135000)
        self.assertSameReturn(there, here)

    def test_the_account_in_the_banks_currency_is_sold_first(self):
        """Whichever of the two is listed first."""
        gainful, dear = ((400000, 20000),), ((120000, 110000),)
        for in_cad, in_usd in ((gainful, dear), (dear, gainful)):
            with self.subTest(cad_lots=in_cad):
                one, other = (
                    self.ran(self.held(cad, "CAD", in_cad), self.held(usd, "USD", in_usd), spending=110000)
                    for cad, usd in (("a", "z"), ("z", "a"))
                )
                self.assertSameReturn(one, other)

    def test_a_couples_joint_return(self):
        """Pat's money runs out in December, and Robin's sale for the rest of the tax goes past the first lot."""
        robins = ((2000, 100), (300000, 290000))
        for value in (111000, 109500):
            with self.subTest(pats=value):
                there, here = (
                    self.ran(
                        self.held("u", currency, ((value, 20000),)),
                        spouses=(self.held("v", currency, robins),),
                        spending=110000,
                    )
                    for currency in ("CAD", "USD")
                )
                self.assertSameReturn(there, here)


if __name__ == "__main__":
    unittest.main()
