# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A brokerage account in Canada that a U.S. citizen holds jointly with a spouse: the U.S. taxes each citizen on their half of
its change in value (IRC §1296(a): "a United States person ... shall include in gross income" the excess of the value of the
stock they own over its adjusted basis), whoever's name is first."""

import unittest

import yaml

from ..api import build
from ..cross_border.accounts import ProspectiveSale, prospective_entries_of
from ..model import EventKind
from ..people.payment_unit import PaymentUnit
from ..tax.income import IncomeEntry, IncomeType
from .test_ca_us_citizen_december_sale import citizen, fund

BOTH, CANADIAN = ["CA", "US"], ["CA"]


def couple(titled: list, other: list, *accounts: dict, spending: float = 120000, end: int = 2026) -> dict:
    """Pat, whose ``accounts`` they are, a citizen of the countries of ``titled``, and Robin, of those of ``other``."""
    spec = citizen(*accounts, spending=spending, cash=1000, end=end)
    pat = spec["people"][0]
    del pat["accounts"][1]
    pat["citizenship"] = titled
    bank = {"kind": "bank", "id": "robin_bank", "company": "Credit Union", "balance": 1000, "interest_pct": 0}
    robin = {**pat, "id": "robin", "name": "Robin", "accounts": [bank], "citizenship": other}
    robin["spending"] = {"amount_annual": 0, "growth_pct": 0}
    spec["people"].append(robin)
    spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["meta"]["accepted_warnings"] += ["missing_spending"]
    return spec


def ran(spec: dict):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    return model, model.run()


def us_returns(model, result) -> dict:
    """The U.S. return by year that each U.S. citizen, or two of them, files."""
    ids = {
        person.unique_id: key
        for key, person in model.household.people.items()
        if any(citizenship.country == "US" for citizenship in person.citizenships)
    }
    return {(ids[one.unit_id], one.year): one for one in result.tax_returns.values() if one.unit_id in ids}


class TestTheTitleOfAJointFund(unittest.TestCase):
    def cash(self, model) -> float:
        self.assertEqual(model.event_log.of_kind(EventKind.SHORTFALL_DEBT), [])
        return sum(item.balance for item in model.household.items.values() if type(item).__name__ == "BankAccount")

    def test_the_citizens_half(self):
        """800,000 that cost 100,000: the citizen's half has risen by CAD 350,000, USD 250,000 at 1.4, sold or not."""
        tax = []
        for titled, other, who in ((BOTH, CANADIAN, "pat"), (CANADIAN, BOTH, "robin")):
            with self.subTest(titled=titled):
                model, result = ran(couple(titled, other, fund(800000, 100000, joint=True)))
                ((key, tax_return),) = us_returns(model, result).items()
                self.assertEqual(key, (who, 2026))
                self.assertAlmostEqual(tax_return.agi, 250000, places=2)
                self.assertAlmostEqual(self.cash(model), 0, delta=1.5)
                tax.append(tax_return.total_tax)
        self.assertAlmostEqual(*tax, places=2)

    def test_years_of_growth_and_a_us_dollar_fund(self):
        """The two titles give the same returns, and no December sale leaves a debt or cash."""
        for currency in ("CAD", "USD"):
            found = []
            for titled, other in ((BOTH, CANADIAN), (CANADIAN, BOTH)):
                account = fund(700000, 300000, currency, joint=True, growth_pct=6)
                model, result = ran(couple(titled, other, account, end=2028))
                self.assertLess(self.cash(model), 20000)
                found.append([one.total_tax for one in us_returns(model, result).values()])
            with self.subTest(currency=currency):
                self.assertEqual(len(found[0]), 3)
                for one, two in zip(*found, strict=True):
                    self.assertAlmostEqual(one, two, delta=0.05)

    def test_two_citizens(self):
        """Their joint return has the whole rise: USD 500,000."""
        model, result = ran(couple(BOTH, BOTH, fund(800000, 100000, joint=True)))
        ((_, tax_return),) = us_returns(model, result).items()
        self.assertAlmostEqual(tax_return.agi, 500000, places=2)
        self.assertAlmostEqual(self.cash(model), 0, delta=1.5)

    def test_beside_a_fund_of_one_owner(self):
        """Robin's joint half and the whole of their own: USD (150,000 + 60,000) / 1.4 of rise."""
        spec = couple(CANADIAN, BOTH, fund(400000, 100000, joint=True), spending=60000)
        spec["people"][1]["accounts"].append(fund(90000, 30000, id="own"))
        model, result = ran(spec)
        ((_, tax_return),) = us_returns(model, result).items()
        self.assertAlmostEqual(tax_return.agi, 210000 / 1.4, places=2)
        self.assertAlmostEqual(self.cash(model), 0, delta=1.5)

    def test_a_fund_of_the_other_spouse(self):
        """Pat, no U.S. person, has a fund of their own: nothing of its sale is on a U.S. return (IRC §871(a)(2)), so sizing it
        counts the Canadian tax alone, as for a couple who are both Canadian."""
        previews = []
        for other in (BOTH, CANADIAN):
            model = build(yaml.safe_dump(couple(CANADIAN, other, fund(900000, 50000))), seed=1)
            unit = PaymentUnit.build(model.household.people["pat"].family)[0]
            previews.append([unit._taxes_with_sale(gross) for gross in (0, 100000, 600000)])
        self.assertGreater(previews[0][2], 100000)
        self.assertEqual(*previews)

    def test_the_survivor_goes_on_from_their_half(self):
        """The late citizen's half has its value for its basis (IRC §1014, §1296(i)), so a fund that no longer grows adds nothing
        to the couple's income after the year it was first taxed, whichever of them dies before a sale of the next year."""
        for late in ("pat", "robin"):
            with self.subTest(late=late):
                spec = couple(BOTH, BOTH, fund(800000, 100000, joint=True), end=2028)
                spec["events"] = [{"action": "die", "person": late, "at": {"year": 2027, "month": 1}}]
                model, result = ran(spec)
                agi = {year: one.agi for (_, year), one in us_returns(model, result).items()}
                self.assertAlmostEqual(agi[2026], 500000, places=2)
                self.assertAlmostEqual(agi[2027], 0, delta=1)
                self.assertAlmostEqual(agi[2028], 0, delta=1)


class TestASaleOnTwoReturns(unittest.TestCase):
    def test_each_owners_share_of_the_gain(self):
        """A sale of 40,000 from a joint fund of 80,000 that cost 20,000, and 10,000 from one of Pat's own without a gain."""
        spec = couple(CANADIAN, BOTH, fund(80000, 20000, joint=True), fund(10000, 10000, id="own"))
        model = build(yaml.safe_dump(spec), seed=1)
        pat, robin = (model.household.people[key] for key in ("pat", "robin"))
        long_term, short_term = IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN
        for taken, whole, half in ((40000, 30000, 15000), (90000, 60000, 30000)):
            sale = ProspectiveSale(pat, taken)
            entries = [
                (pat, IncomeEntry(long_term, whole, currency="CAD", origin=sale)),
                (pat, IncomeEntry(short_term, 0.0, currency="CAD")),
            ]
            with self.subTest(taken=taken):
                self.assertEqual(prospective_entries_of([pat, robin], entries), tuple(entries))
                for owner in (pat, robin):
                    found = prospective_entries_of([owner], entries)
                    self.assertEqual(
                        [(who, one.income_type) for who, one in found], [(owner, long_term), (owner, short_term)]
                    )
                    self.assertAlmostEqual(found[0][1].amount, half, places=6)
                    self.assertEqual(found[1][1].amount, 0)


if __name__ == "__main__":
    unittest.main()
