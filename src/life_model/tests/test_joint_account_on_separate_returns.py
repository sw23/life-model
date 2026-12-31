# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A couple who pay separately and hold a brokerage account jointly: each reports half of what is sold in December to pay the year's
tax, whichever of them the account is titled to, and the sale raises that tax and no more.

Each spouse's share of a joint account's income is by the account's rule (the spec's ``accounts[].joint``: half and half between
their returns; IRS Publication 550, "Joint accounts", has the split follow local law). The two spouses here are alike but for the
title, so moving it from one to the other swaps their returns and changes nothing else.
"""

import unittest

import yaml

from ..api import build
from ..model import EventKind
from ..tax.income import IncomeType

GAINS = (IncomeType.LONG_TERM_CAPITAL_GAIN, IncomeType.SHORT_TERM_CAPITAL_GAIN)
SEPARATELY = [{"election": "married_filing_separately", "person": "pat"}]
YEARS = (2026, 2027)


def bank(key: str, balance: float) -> dict:
    return {"kind": "bank", "id": key, "company": "Community Bank", "balance": balance, "interest_pct": 0}


def fund(key: str) -> dict:
    """900,000 that cost 100,000: eight ninths of a sale is gain."""
    lot = {"value": 900000, "cost_basis": 100000, "acquired_year": 2010, "acquired_month": 1}
    fields = {"growth_pct": 0, "dividend_yield_pct": 0, "joint": True, "lots": [lot]}
    return {"kind": "brokerage", "id": key, "company": "Example Brokerage", **fields}


def couple(country: str, **titled) -> dict:
    """Pat and Robin, with the funds titled to each (``pat``, ``robin``: their yearly spending). Whoever has one lives on it, the
    other on savings."""
    place = {"country": country, **({"state": "NY"} if country == "US" else {"province": "ON"})}
    people = []
    for who in ("pat", "robin"):
        accounts = [bank(f"bank_{who}", 1000 if who in titled else 100000)]
        accounts += [fund(f"fund_{who}")] if who in titled else []
        person = {"id": who, "name": who.title(), "birth": "1970-03", "age": 55, "retirement_age": 60}
        spending = {"amount_annual": titled.get(who, 12000), "growth_pct": 0}
        people.append({**person, "residency": [place], "spending": spending, "accounts": accounts})
    return {
        "meta": {
            "name": "couple",
            "start_year": YEARS[0],
            "end_year": YEARS[-1],
            "default_country": country,
            "accepted_warnings": ["zero_growth", "fixed_growth", "cash_not_invested"],
        },
        "people": people,
        "relationships": {"marriages": [{"spouses": ["pat", "robin"]}]},
    }


class _Couples:
    """The tests, for a country whose return of a year ``reported`` reads the gain of."""

    country: str

    def ran(self, one_bank: bool = False, **titled):
        spec = couple(self.country, **titled) | self.extra()
        if one_bank:
            pat, robin = spec["people"]
            pat["accounts"][0]["joint"] = True
            del robin["accounts"][0]
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        self.keep_apart(model)
        self.result = model.run()
        return model

    def extra(self) -> dict:
        return {}

    def keep_apart(self, model) -> None:
        pass

    def reported(self, model, year: int) -> dict:
        raise NotImplementedError

    def sold(self, model, year: int) -> float:
        """What the sales of the year brought."""
        return sum(one.amount for one in model.event_log.list if one.kind is EventKind.FORCED_SALE and one.year == year)

    def check(self, model) -> None:
        self.assertEqual([one for one in model.event_log.list if one.kind is EventKind.SHORTFALL_DEBT], [])
        for year in YEARS:
            half = self.sold(model, year) * 8 / 9 / 2
            self.assertGreater(half, 0)
            for who, gain in self.reported(model, year).items():
                self.assertAlmostEqual(gain, half, delta=0.05, msg=(year, who))

    def test_whoever_holds_the_title(self):
        for who in ("pat", "robin"):
            with self.subTest(titled=who):
                self.check(self.ran(**{who: 200000}))

    def test_each_holds_the_title_of_one(self):
        """Each one's December sale raises the other's tax too."""
        for pat, robin in ((150000, 200000), (200000, 150000)):
            with self.subTest(pats=pat, robins=robin):
                self.check(self.ran(pat=pat, robin=robin))

    def test_the_cash_of_both_is_in_one_joint_bank_account(self):
        """Each pays from it, so what one has raised there for their tax is not the other's to count on."""
        for titled in ({"pat": 150000, "robin": 200000}, {"pat": 200000, "robin": 150000}):
            with self.subTest(titled=titled):
                self.check(self.ran(one_bank=True, **titled))


class TestAUSCoupleFilingSeparately(_Couples, unittest.TestCase):
    country = "US"

    def extra(self) -> dict:
        return {"tax_elections": SEPARATELY}

    def reported(self, model, year: int) -> dict:
        """Neither has any other income, so the gain is the adjusted gross income."""
        found = {one.unit_id: one.agi for one in self.result.tax_returns.for_year(year)}
        self.assertEqual(len(found), 2)
        return found


class TestACanadianCouple(_Couples, unittest.TestCase):
    """The household's own rule keeps their money apart (``Family(shared_waterfall=False)``)."""

    country = "CA"

    def keep_apart(self, model) -> None:
        for person in model.household.people.values():
            person.family.shared_waterfall = False

    def reported(self, model, year: int) -> dict:
        people = model.household.people.items()
        return {who: 2 * one.profile("CA").returns[year].detail.lines.get("T1:12700", 0.0) for who, one in people}

    def test_ones_own_cash_in_another_currency_pays_before_the_joint_account(self):
        """One's own bank account is in U.S. dollars (1.40 Canadian dollars each), the joint one in Canadian dollars: the tax,
        in Canadian dollars, comes out of one's own first, so the cash in the joint one is there for the other's tax."""
        for title in ("pat", "robin"):
            with self.subTest(joint_account_titled_to=title):
                spec = couple("CA", pat=150000, robin=200000)
                for person in spec["people"]:
                    joint = person["id"] == title
                    person["accounts"][0] |= {"joint": True} if joint else {"currency": "USD"}
                spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.4}}}}
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                self.keep_apart(model)
                self.result = model.run()
                self.check(model)


if __name__ == "__main__":
    unittest.main()
