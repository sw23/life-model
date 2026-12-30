# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A home in Ontario: land transfer tax, mortgage insurance and the principal residence exemption, by hand."""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.property import exempt_share, insurance_premium, land_transfer_tax, minimum_down_payment
from ..spec.validate import validate_spec
from .test_ca_payroll import employee, returned

LAW = CAConfigModel.load_defaults().for_year(2026).this_year.housing
NO_COSTS = {"property_tax_pct": 0, "insurance_pct": 0}


def codes(spec) -> set:
    return {finding.code for finding in validate_spec(spec)}


def household(housing=(), events=(), bank: float = 400000) -> dict:
    account = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": bank, "interest_pct": 0}
    spec = employee(jobs=[], accounts=[account], housing=list(housing))
    spec["events"] = list(events)
    spec["meta"]["accepted_warnings"] += ["country_data_partial"]
    return spec


def home(key: str, price: float, **fields) -> dict:
    return {
        "kind": "home",
        "id": key,
        "name": key,
        "purchase_price": price,
        "value_growth_pct": 0,
        "expenses": NO_COSTS,
    } | fields


def purchase(price: float, down: float, *, years: int = 25, month: int = 3, **canada) -> dict:
    mortgage = {"original_amount": price - down, "rate_pct": 4, "term_years": years}
    event = {"action": "buy_home", "person": "pat", "at": {"year": 2026, "month": month}, "down_payment": down}
    event |= {"closing_cost_pct": 0, "home": home("condo", price, **({"mortgage": mortgage} if down < price else {}))}
    return event | ({"canada": canada} if canada else {})


class TestTheAmounts(unittest.TestCase):
    def test_land_transfer_tax(self):
        for price, toronto, first_time, expected in (
            (500000, False, False, 6475),  # 275 + 1,950 + 2,250 + 2,000
            (500000, False, True, 2475),
            (368000, False, True, 0),  # the refund covers all of 275 + 1,950 + 1,770 = 3,995
            (500000, True, False, 12950),
            (500000, True, True, 4475),  # 2,475 and 6,475 - 4,475
            (3500000, False, False, 73975),  # 4,475 + 32,000 + 37,500
            (3500000, True, False, 73975 + 83475),  # 4,475 + 32,000 + 25,000 + 22,000
        ):
            with self.subTest(price=price, toronto=toronto, first_time=first_time):
                found = land_transfer_tax(price, LAW, toronto=toronto, first_time=first_time)
                self.assertAlmostEqual(found, expected, places=6)

    def test_torontos_rates_rose_in_april_2026(self):
        # Ontario's on 6,000,000 is 4,475 + 32,000 + 100,000 = 136,475. Toronto's is 61,475 up to 3,000,000, then
        # 35,000 + 45,000 + 55,000 to March and 44,000 + 54,500 + 65,000 from April.
        for price, month, expected in (
            (3000000, 3, 122950),
            (3000000, 4, 122950),
            (4000000, 3, 86475 + 61475 + 35000),
            (4000000, 4, 86475 + 61475 + 44000),
            (6000000, 1, 136475 + 61475 + 135000),
            (6000000, 4, 136475 + 61475 + 163500),
        ):
            with self.subTest(price=price, month=month):
                self.assertAlmostEqual(land_transfer_tax(price, LAW, toronto=True, month=month), expected, places=6)

    def test_mortgage_insurance(self):
        for price, loan, years, expected in (
            (500000, 400000, 25, 0),  # 80%
            (500000, 410000, 25, 11480),  # 82%: 2.8%
            (500000, 450000, 25, 13950),  # 90%: 3.1%
            (500000, 450000, 30, 14850),  # and 0.2% for 30 years
            (500000, 475000, 25, 19000),  # 95%: 4%
            (1500000, 1300000, 25, 0),  # too dear to insure
        ):
            with self.subTest(price=price, loan=loan, years=years):
                self.assertAlmostEqual(insurance_premium(price, loan, years, LAW), expected, places=6)

    def test_the_least_down_payment(self):
        for price, expected in ((400000, 20000), (800000, 55000), (1600000, 320000)):
            with self.subTest(price=price):
                self.assertAlmostEqual(minimum_down_payment(price, LAW), expected, places=6)


class TestAPurchase(unittest.TestCase):
    def test_the_tax_is_paid_and_the_premium_borrowed(self):
        for canada, tax in (({}, 6475), ({"municipality": "Toronto"}, 12950), ({"first_time_buyer": True}, 2475)):
            with self.subTest(canada=canada):
                model = build(
                    yaml.safe_dump(household(events=[purchase(500000, 50000, **canada)])), seed=1, checks="strict"
                )
                model.step()
                model.step()
                before = model.household.items["bank"].balance
                model.step()
                condo = model.household.items["condo"]
                # The month's 2,000 of spending is paid too; the first mortgage payment is April's.
                self.assertAlmostEqual(condo.mortgage.loan_amount, 463950, places=6)
                self.assertAlmostEqual(before - model.household.items["bank"].balance, 50000 + tax + 2000, delta=0.02)

    def test_a_purchase_pays_the_rates_of_its_month(self):
        for month, tax in ((3, 182950), (4, 191950)):
            with self.subTest(month=month):
                event = purchase(4000000, 4000000, month=month, municipality="Toronto")
                model = build(yaml.safe_dump(household(events=[event], bank=5000000)), seed=1, checks="strict")
                model.run()
                paid = sum(e.amount for e in model.ledger.entries if e.sink == "CA: Ontario Ministry of Finance")
                self.assertAlmostEqual(paid, tax, places=6)

    def test_the_findings(self):
        spec = household(events=[purchase(500000, 10000)])
        self.assertIn("down_payment_below_minimum", codes(spec))
        spec = household(events=[purchase(500000, 50000)])
        self.assertNotIn("down_payment_below_minimum", codes(spec))
        spec["events"][0]["home"]["canada"] = {"municipality": "Toronto"}
        self.assertIn("purchase_municipality_misplaced", codes(spec))
        spec["events"][0]["canada"] = {"municipality": "Toronto"}
        self.assertNotIn("purchase_municipality_misplaced", codes(spec))


class TestASale(unittest.TestCase):
    def sold(self, housing, events):
        model = build(yaml.safe_dump(household(housing, events)), seed=1, checks="strict")
        result = model.run()
        return model, returned(result, model, "pat", 2026).detail.lines

    def sale(self, key: str, month: int = 6) -> dict:
        return {
            "action": "sell_home",
            "person": "pat",
            "at": {"year": 2026, "month": month},
            "home": key,
            "selling_cost_pct": 0,
        }

    def test_the_gain_on_the_only_home_is_exempt(self):
        house = home("house", 300000, current_value=500000, purchase_year=2016)
        _, lines = self.sold([house], [self.sale("house")])
        self.assertEqual(lines["T1:15000"], 0)

    def test_two_homes_share_the_years(self):
        # Both owned 2016 to 2026, 11 years. The house takes 10 of them, so 2 / 11 of the cottage's 110,000 is exempt:
        # 90,000 is a gain, half of it taxable.
        house = home("house", 300000, current_value=500000, purchase_year=2016)
        cottage = home("cottage", 200000, current_value=310000, purchase_year=2016)
        _, lines = self.sold([house, cottage], [self.sale("house"), self.sale("cottage", 7)])
        self.assertAlmostEqual(lines["T1:12700"], 45000, places=6)

    def test_asking_about_a_home_that_is_kept_uses_no_years(self):
        house = home("house", 300000, current_value=500000, purchase_year=2016)
        cottage = home("cottage", 200000, current_value=310000, purchase_year=2016)
        model = build(yaml.safe_dump(household([house, cottage])), seed=1, checks="strict")
        items, pat = model.household.items, model.household.people["pat"]
        self.assertEqual(exempt_share(items["house"], pat, 2026), 1.0)
        self.assertEqual(exempt_share(items["cottage"], pat, 2026), 1.0)

    def test_a_home_sold_within_a_year_is_income_in_full(self):
        bought = purchase(300000, 300000, month=2)
        bought["home"]["current_value"] = 340000
        _, lines = self.sold([], [bought, self.sale("condo", 8)])
        self.assertAlmostEqual(lines["T1:13000"], 40000, places=6)
        self.assertNotIn("T1:12700", lines)

    def test_no_year_left_to_designate(self):
        # The first home takes 2005 to 2025 and the second 2026: 2/22 of 220,000 is exempt. The third has no year, so all of
        # its 170,000 is a gain: half of 200,000 + 170,000.
        homes = [
            home("first", 300000, current_value=400000, purchase_year=2005),
            home("second", 300000, current_value=520000, purchase_year=2005),
            home("third", 300000, current_value=470000, purchase_year=2010),
        ]
        _, lines = self.sold(homes, [self.sale("first", 5), self.sale("second", 6), self.sale("third", 7)])
        self.assertAlmostEqual(lines["T1:12700"], 185000, places=6)

    def test_a_home_owned_in_one_calendar_year(self):
        # Without a purchase year each counts from 2026. The first is exempt for that year, and the second has none.
        homes = [home(key, 300000, current_value=400000) for key in ("first", "second")]
        _, lines = self.sold(homes[:1], [self.sale("first")])
        self.assertEqual(lines["T1:15000"], 0)
        _, lines = self.sold(homes, [self.sale("first"), self.sale("second", 7)])
        self.assertAlmostEqual(lines["T1:12700"], 50000, places=6)
