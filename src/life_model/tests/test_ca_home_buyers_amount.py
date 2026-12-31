# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The home buyers' amount (T1 line 31270), by the CRA's page of the line (which names s.118.05 of the Income Tax Act).

10,000 at the lowest rate, 1,400, for a home in Canada bought by the person or their spouse, if the person did not live "in
another home inside or outside Canada that you (or your spouse or common-law partner) owned in the year of acquisition or in any
of the four preceding years". "The total of the amounts claimed by all eligible persons for the same home cannot be more than the
maximum credit for the year."
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.couple import couple_terms
from ..countries.ca.home_buyers import share
from ..countries.ca.t1 import T1Facts, federal_return
from .test_ca_payroll import employee

BANK = {"kind": "bank", "company": "Community Bank", "balance": 900000, "interest_pct": 0}


def home(key: str, price: float, **more) -> dict:
    found = {"kind": "home", "id": key, "name": key.capitalize(), "value_growth_pct": 0}
    return {**found, "expenses": {"property_tax_pct": 0, "insurance_pct": 0}, "purchase_price": price, **more}


def buy(key: str = "condo", person: str = "pat", *, year: int = 2026, month: int = 5, **more) -> dict:
    event = {"action": "buy_home", "person": person, "at": {"year": year, "month": month}, "down_payment": 300000}
    return {**event, "closing_cost_pct": 0, "home": home(key, 300000, **more)}


def household(*events: dict, robin: float | None = None, owned: list = (), end: int = 2026, pay: float = 80000) -> dict:
    """Pat, paid ``pay``, who owns the homes ``owned``, and Pat's spouse Robin when ``robin`` says what they are paid."""
    jobs = [{"id": "pats", "company": "Example Analytics", "salary_annual": pay}]
    spec = employee(accounts=[{**BANK, "id": "bank"}], housing=list(owned), jobs=jobs)
    if robin is not None:
        (pat,) = spec["people"]
        jobs = [{"id": "robins", "company": "Example Consulting LLC", "salary_annual": robin}] if robin else []
        accounts = [{**BANK, "id": "savings"}]
        spec["people"].append(
            {**pat, "id": "robin", "name": "Robin", "jobs": jobs, "accounts": accounts, "housing": []}
        )
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = list(events)
    spec["meta"]["end_year"] = end
    spec["meta"]["accepted_warnings"] += ["unmarried_adults", "earlier_returns_not_given", "fixed_growth"]
    return spec


def lines(spec: dict, year: int = 2026) -> dict:
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    people = dict(model.household.people)
    model.run()
    return {key: who.profile("CA").returns[year].detail.lines for key, who in people.items()}


def claimed(spec: dict, year: int = 2026) -> dict:
    return {key: found.get("T1:31270", 0.0) for key, found in lines(spec, year).items()}


class TestOnePerson(unittest.TestCase):
    def test_a_first_home(self):
        before, after = lines(household())["pat"], lines(household(buy()))["pat"]
        self.assertEqual((before.get("T1:31270"), after["T1:31270"]), (None, 10000))
        self.assertAlmostEqual(before["T1:42000"] - after["T1:42000"], 1400, places=6)
        self.assertAlmostEqual(before["T1:42800"], after["T1:42800"], places=6)  # no Ontario credit

    def test_only_for_the_year_of_the_purchase(self):
        spec = household(buy(), end=2027)
        self.assertEqual((claimed(spec)["pat"], claimed(spec, 2027)["pat"]), (10000, 0))

    def test_not_with_another_home(self):
        self.assertEqual(claimed(household(buy(), owned=[home("cottage", 200000, purchase_year=2015)]))["pat"], 0)

    def test_not_after_a_sale_in_the_year(self):
        sold = {"action": "sell_home", "person": "pat", "home": "cottage", "at": {"year": 2026, "month": 2}}
        spec = household(sold, buy(), owned=[home("cottage", 200000, purchase_year=2015)])
        self.assertEqual(claimed(spec)["pat"], 0)

    def test_five_years_after_a_sale(self):
        sold = {"action": "sell_home", "person": "pat", "home": "cottage", "at": {"year": 2026, "month": 2}}
        owned = [home("cottage", 200000, purchase_year=2015)]
        for year, expected in ((2030, 0), (2031, 10000)):
            with self.subTest(year=year):
                spec = household(sold, buy(year=year), owned=owned, end=year)
                self.assertEqual(claimed(spec, year)["pat"], expected)

    def test_the_first_of_two_homes(self):
        self.assertEqual(claimed(household(buy(), buy("cabin", month=9)))["pat"], 10000)


class TestACouple(unittest.TestCase):
    def test_the_two_claim_it_once(self):
        # Both have tax to reduce: the higher income claims it.
        self.assertEqual(claimed(household(buy(joint=True), robin=60000)), {"pat": 10000, "robin": 0})
        self.assertEqual(claimed(household(buy(joint=True), robin=120000)), {"pat": 0, "robin": 10000})

    def test_a_spouse_of_the_buyer(self):
        # Pat has no pay, and no tax. The home is Pat's alone.
        self.assertEqual(claimed(household(buy(joint=False), robin=60000, pay=0.01))["robin"], 10000)

    def test_what_one_does_not_need_goes_to_the_other(self):
        # Pat's pay of 25,000 is 24,785 of net income less 21,275.13 of amounts: about 3,500 is all that reduces Pat's tax.
        found = lines(household(buy(joint=True), robin=24000, pay=25000))
        claims = [found[who].get("T1:31270", 0.0) for who in ("pat", "robin")]
        self.assertGreater(min(claims), 0)
        self.assertLess(sum(claims), 10000)
        self.assertAlmostEqual(found["pat"]["T1:42000"] + found["robin"]["T1:42000"], 0, places=6)

    def test_the_other_ones_home(self):
        # Robin's cottage counts against both.
        spec = household(buy(joint=True), robin=60000)
        spec["people"][1]["housing"] = [home("cottage", 200000, purchase_year=2015, joint=False)]
        self.assertEqual(claimed(spec), {"pat": 0, "robin": 0})

    def test_the_arithmetic(self):
        for amounts, useful, first, expected in (
            ((10000, 10000), (50000, 50000), 0, (10000, 0)),
            ((10000, 10000), (3000, 50000), 0, (3000, 7000)),
            ((0, 10000), (50000, 4000), 0, (0, 4000)),
            ((10000, 0), (50000, 4000), 1, (10000, 0)),
        ):
            with self.subTest(amounts=amounts, useful=useful, first=first):
                self.assertEqual(share(amounts, useful, first), expected)


class TestTheTransferToASpouse(unittest.TestCase):
    """Schedule 2 (5000-S2, 2025): the age and pension amounts a spouse does not need are those above taxable income
    less their basic amount (line 8) and line 96 of the T1, which has the home buyers' amount. So the claim comes
    first."""

    LAW = CAConfigModel.load_defaults().for_year(2026).this_year

    def terms(self, higher: float = 0.0, lower: float = 10000.0) -> tuple:
        """A couple of 67 with pensions of 90,000 and 30,000, and what each could claim."""
        facts = (
            T1Facts(age=67, pension=90000, home_buyers_amount=higher),
            T1Facts(age=67, pension=30000, home_buyers_amount=lower),
        )
        return facts, couple_terms(facts, 0, 0.0, self.LAW)

    def test_the_claim_leaves_the_other_amounts_to_the_spouse(self):
        # 30,000 less 16,452 less 10,000 is 3,548, so 9,208 + 2,000 - 3,548 = 7,660 goes to the spouse. All of the
        # 10,000 is worth 14%.
        facts, found = self.terms()
        self.assertAlmostEqual(found.terms[1].home_buyers_claim, 10000, places=6)
        self.assertAlmostEqual(found.terms[0].transferred, 7660, places=6)
        self.assertAlmostEqual(self.terms(lower=0.0)[1].tax - found.tax, 1400, places=6)
        self.assertEqual(federal_return(facts[1], found.terms[1], self.LAW.federal).tax, 0)

    def test_whoever_qualifies_it_saves_the_same(self):
        without = self.terms(lower=0.0)[1].tax
        for higher, lower in ((10000, 0), (10000, 10000)):
            with self.subTest(higher=higher, lower=lower):
                found = self.terms(higher, lower)[1]
                self.assertAlmostEqual(without - found.tax, 1400, places=6)
                self.assertLessEqual(sum(one.home_buyers_claim for one in found.terms), 10000)


class TestADeath(unittest.TestCase):
    def die(self, month: int = 8) -> dict:
        return {"action": "die", "person": "pat", "at": {"year": 2026, "month": month}}

    def with_heir(self, *events, **more) -> dict:
        spec = household(*events, robin=60000, **more)
        del spec["relationships"]
        return spec

    def test_the_final_return_has_it_and_the_heir_does_not(self):
        self.assertEqual(claimed(self.with_heir(buy(), self.die())), {"pat": 10000, "robin": 0})

    def test_nobody_inherits(self):
        self.assertEqual(claimed(household(buy(), self.die())), {"pat": 10000})

    def test_somebody_who_had_another_home(self):
        owned = [home("cottage", 200000, purchase_year=2015)]
        self.assertEqual(claimed(self.with_heir(buy(), self.die(), owned=owned)), {"pat": 0, "robin": 0})

    def test_a_home_the_survivor_buys_after_the_death(self):
        # Nobody bought it as Pat's spouse, so Pat's last return has none of it.
        found = claimed(household(self.die(), buy(person="robin", month=11, joint=False), robin=60000))
        self.assertEqual(found, {"pat": 0, "robin": 10000})

    def test_the_survivor_of_the_buyer(self):
        found = claimed(household(buy(joint=True), self.die(), robin=60000))
        self.assertEqual(sum(found.values()), 10000)


if __name__ == "__main__":
    unittest.main()
