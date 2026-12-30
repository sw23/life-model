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
from ..spec import dumps, spec_from_model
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

    def cost(self, event) -> float:
        model = build(yaml.safe_dump(household(events=[event], bank=900000)), seed=1, checks="strict")
        model.run()
        return model.household.items["condo"].cost_basis

    def test_what_was_paid_to_buy_joins_the_cost(self):
        # 600,000, the land transfer tax of 8,475 (275 + 1,950 + 2,250 + 4,000), as much again in Toronto, and closing costs of 1%.
        # A first-time buyer gets 4,000 and 4,475 of the taxes back.
        for canada, taxes in (
            ({}, 8475),
            ({"municipality": "Toronto"}, 16950),
            ({"municipality": "Toronto", "first_time_buyer": True}, 8475),
        ):
            with self.subTest(canada=canada):
                event = purchase(600000, 600000, **canada) | {"closing_cost_pct": 1}
                self.assertAlmostEqual(self.cost(event), 606000 + taxes, places=6)

    def test_the_mortgage_insurance_premium_is_no_cost_of_the_home(self):
        # 13,950 is added to the mortgage (test_the_tax_is_paid_and_the_premium_borrowed). The tax is 6,475.
        self.assertAlmostEqual(self.cost(purchase(500000, 50000)), 506475, places=6)

    def test_a_cost_basis_that_is_given_stays(self):
        event = purchase(600000, 600000, municipality="Toronto") | {"closing_cost_pct": 1}
        event["home"]["cost_basis"] = 610000
        self.assertAlmostEqual(self.cost(event), 610000, places=6)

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
        # 40,000 less the land transfer tax of 275 + 1,950 + 750.
        self.assertAlmostEqual(lines["T1:13000"], 37025, places=6)
        self.assertNotIn("T1:12700", lines)

    def test_a_flipped_home_less_every_cost(self):
        # 700,000 - 35,000 - (600,000 + 6,000 + 16,950).
        bought = purchase(600000, 600000, month=2, municipality="Toronto") | {"closing_cost_pct": 1}
        bought["home"]["current_value"] = 700000
        sale = self.sale("condo", 8) | {"selling_cost_pct": 5}
        model = build(yaml.safe_dump(household([], [bought, sale], bank=900000)), seed=1, checks="strict")
        lines = returned(model.run(), model, "pat", 2026).detail.lines
        self.assertAlmostEqual(lines["T1:13000"], 42050, places=6)

    def test_a_partial_exemption_is_of_the_gain_after_the_selling_costs(self):
        # The cottage gained 310,000 - 15,500 - 200,000 = 94,500 over 11 years. A house owned as long leaves it one year:
        # 9/11 is a gain. A house of 2024 takes two of its three years and leaves it nine: 1/11 is a gain.
        cottage = home("cottage", 200000, current_value=310000, purchase_year=2016)
        for year, taxed in ((2016, 94500 * 9 / 11), (2024, 94500 / 11)):
            with self.subTest(year=year):
                house = home("house", 300000, current_value=500000, purchase_year=year)
                sales = [self.sale("house"), self.sale("cottage", 7)]
                _, lines = self.sold([house, cottage], [sale | {"selling_cost_pct": 5} for sale in sales])
                self.assertAlmostEqual(lines["T1:12700"], taxed / 2, places=6)

    def test_a_home_sold_without_a_gain_uses_no_years(self):
        # 310,000 - 15,500 is less than the house cost, so the cottage has all of its years.
        house = home("house", 300000, current_value=310000, purchase_year=2016)
        cottage = home("cottage", 200000, current_value=310000, purchase_year=2016)
        sales = [self.sale("house") | {"selling_cost_pct": 5}, self.sale("cottage", 7)]
        _, lines = self.sold([house, cottage], sales)
        self.assertEqual(lines["T1:15000"], 0)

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


class TestACouplesHome(unittest.TestCase):
    """Each owner of a joint home reports their half of the gain, less the exemption on that half."""

    HOUSE = home("house", 300000, current_value=500000, purchase_year=2016)
    COTTAGE = home("cottage", 200000, current_value=310000, purchase_year=2016)

    def couple(self, housing, events, *, lists: str = "pat") -> dict:
        spec = household([], events, bank=900000)
        (pat,) = spec["people"]
        sam = {**pat, "id": "sam", "name": "Sam", "accounts": [{**pat["accounts"][0], "id": "savings"}]}
        spec["people"].append(sam)
        next(who for who in spec["people"] if who["id"] == lists)["housing"] = list(housing)
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "sam"]}]}
        return spec

    def gains(self, spec, line: str = "T1:12700") -> list:
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        result = model.run()
        self.model = model
        return [returned(result, model, who, 2026).detail.lines.get(line, 0.0) for who in ("pat", "sam")]

    def sale(self, key: str, month: int = 6, person: str = "pat") -> dict:
        sale = {"action": "sell_home", "person": person, "at": {"year": 2026, "month": month}, "home": key}
        return sale | {"selling_cost_pct": 0}

    def test_the_gain_is_split(self):
        # 2/11 of 110,000 is exempt (test_two_homes_share_the_years): 90,000 is a gain, 45,000 each.
        for lists in ("pat", "sam"):
            with self.subTest(lists=lists):
                sales = [self.sale("house", person=lists), self.sale("cottage", 7, lists)]
                found = self.gains(self.couple([self.HOUSE, self.COTTAGE], sales, lists=lists))
                for one in found:
                    self.assertAlmostEqual(one, 22500, places=6)
                sold = self.model.event_log.of_kind("home_sold")
                self.assertAlmostEqual(sold[1].details["taxable_gain"], 90000, places=6)

    def test_a_home_of_one_spouse(self):
        homes = [one | {"joint": False} for one in (self.HOUSE, self.COTTAGE)]
        found = self.gains(self.couple(homes, [self.sale("house"), self.sale("cottage", 7)]))
        self.assertAlmostEqual(found[0], 45000, places=6)
        self.assertEqual(found[1], 0)

    def test_the_only_home(self):
        self.assertEqual(self.gains(self.couple([self.HOUSE], [self.sale("house")])), [0, 0])

    def test_a_flipped_home(self):
        # 340,000 less 300,000 and the land transfer tax of 2,975: 37,025.
        bought = purchase(300000, 300000, month=2)
        bought["home"]["current_value"] = 340000
        for one in self.gains(self.couple([], [bought, self.sale("condo", 8)]), "T1:13000"):
            self.assertAlmostEqual(one, 18512.50, places=6)

    def test_a_joint_home_with_a_spouse_abroad_is_refused(self):
        spec = self.couple([self.HOUSE], [self.sale("house")])
        spec["people"][1]["residency"] = [{"country": "US", "state": "TX"}]
        spec["people"][1]["accounts"][0]["currency"] = "USD"
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
        found = [f for f in validate_spec(spec) if f.code == "country_data_incomplete"]
        self.assertTrue(any("cross_border" in f.message for f in found), found)
        spec["people"][0]["housing"][0] = self.HOUSE | {"joint": False}
        self.assertFalse([f for f in validate_spec(spec) if f.code == "country_data_incomplete"])


HOUSE = home("house", 300000, current_value=500000, purchase_year=2016)
COTTAGE = home("cottage", 200000, current_value=310000, purchase_year=2016)


def sale(key: str, year: int, month: int, person: str = "pat") -> dict:
    event = {"action": "sell_home", "person": person, "at": {"year": year, "month": month}, "home": key}
    return event | {"selling_cost_pct": 0}


def two_people(pats=(), sams=(), events=(), *, end: int = 2026, married: bool = True, citizens=()) -> dict:
    """Pat and Sam in Ontario, each with their own list of homes; ``citizens`` are U.S. citizens too."""
    spec = household(pats, events, bank=900000)
    spec["meta"]["accepted_warnings"] += [] if married else ["unmarried_adults"]
    (pat,) = spec["people"]
    savings = {**pat["accounts"][0], "id": "savings"}
    spec["people"].append({**pat, "id": "sam", "name": "Sam", "accounts": [savings], "housing": list(sams)})
    spec["meta"]["end_year"] = end
    if married:
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "sam"]}]}
    return citizens_of_the_us(spec, *citizens)


def citizens_of_the_us(spec: dict, *citizens: str) -> dict:
    for person in spec["people"]:
        if person["id"] in citizens:
            person["citizenship"] = ["US", "CA"]
    if citizens:
        spec["meta"]["accepted_warnings"] += [
            "citizenship_unspecified",
            "fbar_fatca_reporting",
            "us_tax_without_credit",
        ]
        spec["economy"] = {"currencies": {"USD": {}}, "fx": {"pairs": {"USD/CAD": {"rate": 1.37}}}}
    return spec


def ran(spec):
    model = build(yaml.safe_dump(spec) if isinstance(spec, dict) else dumps(spec), seed=1, checks="strict")
    return model, model.run()


def line_of(spec, year: int, line: str = "T1:12700") -> list:
    """``line`` of each person's Canadian return for ``year``."""
    model, result = ran(spec)
    return [returned(result, model, who, year).detail.lines.get(line, 0.0) for who in model.household.people]


class TestAUSCitizenInCanada(unittest.TestCase):
    """The U.S. and Canada each exempt their own part of a gain, and the Canadian return reads Canada's."""

    def assert_lines(self, found, expected):
        self.assertEqual(len(found), len(expected))
        for one, wanted in zip(found, expected, strict=True):
            self.assertAlmostEqual(one, wanted, places=4)

    def test_two_homes(self):
        # 2/11 of 110,000 is exempt: 90,000 is a gain, 45,000 each, half of it taxable.
        for citizens in (("pat",), ("sam",), ("pat", "sam")):
            with self.subTest(citizens=citizens):
                spec = two_people([HOUSE], [COTTAGE], [sale("house", 2026, 4), sale("cottage", 2026, 5, "sam")])
                self.assert_lines(line_of(citizens_of_the_us(spec, *citizens), 2026), [22500, 22500])

    def test_the_only_home(self):
        # The gain of 1,000,000 is exempt in Canada. The U.S. excludes 250,000 USD of it, 342,500 CAD.
        big = HOUSE | {"current_value": 1300000}
        dollars = {"kind": "bank", "id": "usd", "company": "Example Bank", "balance": 100, "currency": "USD"}
        dollars["interest_pct"] = 0
        couple = two_people([big], [], [sale("house", 2026, 4)], citizens=["pat"])
        alone = citizens_of_the_us(household([big], [sale("house", 2026, 12)]), "pat")
        for spec in (couple, alone):  # the U.S. taxes the rest of the gain, in its dollars
            spec["people"][0]["accounts"] = [{**spec["people"][0]["accounts"][0], "primary": True}, dollars]
        self.assert_lines(line_of(couple, 2026), [0, 0])
        self.assert_lines(line_of(alone, 2026), [0])
        model = build(yaml.safe_dump(alone), seed=1, checks="strict")
        entries = []
        pat = model.household.people["pat"]
        append = pat.income.append
        pat.income.append = lambda entry: (entries.append(entry), append(entry))
        model.run()
        (entry,) = [entry for entry in entries if entry.source == "home_sale"]
        self.assertAlmostEqual(entry.taxable_for("US"), 657500, places=4)
        self.assertAlmostEqual(entry.taxable_for("CA"), 0, places=4)

    def test_a_flipped_home(self):
        # The gain is 100,000, half on each return: the home's one cost is the U.S.'s, the price.
        bought = purchase(600000, 600000, month=2)
        bought["home"]["current_value"] = 700000
        spec = two_people([], [], [bought, sale("condo", 2026, 8)], citizens=["pat"])
        # The U.S. taxes Pat's half as a short-term gain. The ledger needs an account in dollars for that tax.
        dollars = {"kind": "bank", "id": "dollars", "company": "Border Bank", "balance": 1000, "currency": "USD"}
        accounts = spec["people"][0]["accounts"]
        accounts[0]["primary"] = True
        accounts.append(dollars)
        self.assert_lines(line_of(spec, 2026, "T1:13000"), [50000, 50000])

    def test_a_pension_with_the_owners_own_contributions_is_taxed_in_full(self):
        # The U.S. excludes a part of each payment for the basis of 60,000. Canada excludes nothing.
        pension = {
            "kind": "pension",
            "id": "plan",
            "company": "Example Works",
            "vesting_years": 0,
            "benefit_annual": 24000,
        }
        spec = household()
        (pat,) = spec["people"]
        pat |= {"age": 60, "birth": "1966-01"}
        pat["accounts"].append(pension | {"start_age": 60, "employee_basis": 60000})
        model, result = ran(citizens_of_the_us(spec, "pat"))
        self.assertGreater(model.household.items["plan"].monthly_exclusions["US"], 0)
        self.assertAlmostEqual(returned(result, model, "pat", 2026).detail.lines["T1:11500"], 24000, places=4)


class TestYearsBeforeAMarriage(unittest.TestCase):
    """One home a year for a family counts for the years two people were spouses all year (S1-F3-C2, 2.13)."""

    def married_in(self, year: int, month: int, *events, end: int) -> dict:
        marriage = {"action": "marry", "person": "pat", "at": {"year": year, "month": month}, "spouse": "sam"}
        homes = [HOUSE | {"joint": False}], [COTTAGE | {"joint": False}]
        return two_people(*homes, [marriage, *events], end=end, married=False)

    def test_a_home_sold_before_the_marriage(self):
        # Pat's house had 2016 to 2025, when they were not married: all of Sam's years are free.
        spec = self.married_in(2027, 3, sale("house", 2026, 6), sale("cottage", 2028, 6, "sam"), end=2028)
        self.assertEqual(line_of(spec, 2028), [0, 0])

    def test_only_the_years_married_throughout_are_shared(self):
        # Both homes are owned from 2016 to 2030, 15 years, and Pat's takes 2016 to 2029. A marriage in 2027 shares 2028 and
        # 2029, so Sam has 13 years: 14/15 of 110,000 is exempt, and half of the rest is taxed. One in January 2028 shares 2029.
        for (year, month), taxed in (((2027, 3), 110000 / 30), ((2027, 12), 110000 / 30), ((2028, 1), 0)):
            with self.subTest(year=year, month=month):
                events = [sale("house", 2030, 6), sale("cottage", 2030, 7, "sam")]
                pat, sam = line_of(self.married_in(year, month, *events, end=2030), 2030)
                self.assertEqual(pat, 0)
                self.assertAlmostEqual(sam, taxed, places=6)

    def test_a_survivor_keeps_only_the_years_of_the_marriage(self):
        death = {"action": "die", "person": "pat", "at": {"year": 2028, "month": 3}}
        events = [sale("house", 2026, 6), death, sale("cottage", 2028, 6, "sam")]
        model, result = ran(self.married_in(2027, 3, *events, end=2028))
        self.assertEqual(returned(result, model, "sam", 2028).detail.lines.get("T1:12700", 0), 0)


class TestAHouseholdSavedDuringTheRun(unittest.TestCase):
    """A household written back after some months and run on is taxed like the run that was not interrupted."""

    def saved(self, spec: dict, months: int):
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        for _ in range(months):
            model.step()
        written = spec_from_model(model)
        written.meta.accepted_warnings = [*written.meta.accepted_warnings, "earlier_returns_not_given"]
        return written

    def assert_same(self, spec: dict, months: int, year: int, line: str, expected: list):
        for found in (line_of(spec, year, line), line_of(self.saved(spec, months), year, line)):
            for one, wanted in zip(found, expected, strict=True):
                self.assertAlmostEqual(one, wanted, places=4)

    def test_the_years_of_a_home_already_sold(self):
        # The house had 2016 to 2025. The cottage, owned for 12 years, has 2026 and 2027: 3/12 of 110,000 is exempt and
        # 82,500 is a gain, half of it taxable, half on each return.
        spec = two_people([HOUSE, COTTAGE], [], [sale("house", 2026, 4), sale("cottage", 2027, 5)], end=2027)
        self.assert_same(spec, 12, 2027, "T1:12700", [20625, 20625])
        written = self.saved(spec, 12)
        years = list(range(2016, 2026))
        self.assertEqual(
            [(one.person, one.years) for one in written.canada.designated_years], [("pat", years), ("sam", years)]
        )
        self.assertEqual([f for f in validate_spec(written) if f.level == "error"], [])
        self.assertEqual(self.saved(written.model_dump(mode="json", exclude_none=True), 0).canada, written.canada)

    def test_the_month_a_home_was_bought(self):
        # Bought in November and sold in March, within twelve months: 700,000 - (600,000 + 8,475 + 8,475) is income.
        bought = purchase(600000, 600000, month=11, municipality="Toronto")
        bought["home"]["current_value"] = 700000
        spec = household([], [bought, sale("condo", 2027, 3)], bank=900000)
        spec["meta"]["end_year"] = 2027
        self.assert_same(spec, 12, 2027, "T1:13000", [83050])
        (written,) = self.saved(spec, 12).canada.home_purchases
        self.assertEqual((written.home, written.month), ("condo", "2026-11"))

    def test_years_before_a_marriage_stay_the_owners(self):
        spec = TestYearsBeforeAMarriage().married_in(
            2027, 3, sale("house", 2026, 6), sale("cottage", 2028, 6, "sam"), end=2028
        )
        self.assert_same(spec, 24, 2028, "T1:12700", [0, 0])
        self.assertEqual([one.person for one in self.saved(spec, 24).canada.designated_years], ["pat"])

    def test_the_findings(self):
        for block, code in (
            ({"designated_years": [{"person": "lee", "years": [2020]}]}, "unknown_reference"),
            ({"designated_years": [{"person": "pat", "years": [2027]}]}, "designated_year"),
            ({"designated_years": [{"person": "pat", "years": [2020]}] * 2}, "designated_year"),
            ({"home_purchases": [{"home": "shed", "month": "2016-05"}]}, "unknown_reference"),
            ({"home_purchases": [{"home": "house", "month": "2015-05"}]}, "purchase_month"),
            ({"home_purchases": [{"home": "house", "month": "2016-05"}] * 2}, "purchase_month"),
        ):
            with self.subTest(block=block):
                self.assertIn(code, codes(household([HOUSE]) | {"canada": block}))
        right = {"designated_years": [{"person": "pat", "years": [2020, 2025]}]}
        right["home_purchases"] = [{"home": "house", "month": "2016-05"}]
        self.assertFalse([f for f in validate_spec(household([HOUSE]) | {"canada": right}) if f.level == "error"])


if __name__ == "__main__":
    unittest.main()
