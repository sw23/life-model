# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The gain on a home sale is excluded for the main home only, and once in two years (IRC §121; 26 CFR 1.121-1 to -4).

The main home is the first one, for a couple the first spouse's first. Every home cost $100,000 and does not change in value,
and the sales have no costs, so the taxable gain of a sale is the gain less what is excluded. Time counts in whole months: a
sale in June 2028 has had the 24 months from June 2026 on."""

import unittest
import warnings

from ..spec import build_model, spec_from_model
from ..spec.schema import HouseholdSpec
from .test_main_home import COSTS, _household, _person


def _home(name, gain, bought=2015, **options):
    price = {"purchase_price": 100_000, "current_value": 100_000 + gain, "value_growth_pct": 0}
    year = {} if bought is None else {"purchase_year": bought}
    return {"kind": "home", "id": name, "name": name, "expenses": COSTS} | price | year | options


def _event(action, year, month=1, **options):
    return {"action": action, "at": {"year": year, "month": month}} | options


def _sell(name, year, month=1, person="Kim"):
    return _event("sell_home", year, month, person=person, home=name, selling_cost_pct=0)


def _buy(name, gain, year, month=1, person="Kim"):
    home = _home(name, gain, None)
    return _event("buy_home", year, month, person=person, home=home, down_payment=100_000, closing_cost_pct=0)


def _marry(year, month=1):
    return _event("marry", year, month, person="Kim", spouse="Lee")


def _die(person, year, month=1):
    return _event("die", year, month, person=person)


class _Sales(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def taxed(self, people, *events, married=True, end=2034, elections=()):
        """The taxable gain of each home sold, by its name."""
        data = _household(*people, events=events, married=married)
        data["meta"]["end_year"] = end
        data["tax_elections"] = list(elections)
        self.model = build_model(HouseholdSpec.model_validate(data))
        self.model.run()
        sales = self.model.event_log.of_kind("home_sold")
        return {sale.cause.removeprefix("sale of "): round(sale.details["taxable_gain"], 2) for sale in sales}


class TestTheMainHome(_Sales):
    def kim(self, *homes):
        return [_person("Kim", *homes)]

    def test_only_the_first_home(self):
        house, cabin = _home("House", 240_000), _home("Cabin", 240_000, 2020)
        self.assertEqual(self.taxed(self.kim(house, cabin), _sell("House", 2027)), {"House": 0})
        self.assertEqual(self.taxed(self.kim(house, cabin), _sell("Cabin", 2027)), {"Cabin": 240_000})
        self.assertEqual(self.taxed(self.kim(house), _sell("House", 2027)), {"House": 0})

    def test_the_tax(self):
        homes = self.kim(_home("House", 240_000), _home("Cabin", 240_000, 2020))
        taxes = []
        for name in ("House", "Cabin"):
            self.taxed(homes, _sell(name, 2026))
            (filed,) = (r for r in self.model.tax_returns.values() if r.year == 2026)
            taxes.append((filed.agi, filed.federal_tax))
        # $240,000 of gain and nothing else: the standard deduction of 2026 is $16,100, the 0% bracket ends at $49,450, and
        # 3.8% is due on the $40,000 above $200,000: 15% of 174,450 is 26,167.50, and 1,520.
        self.assertEqual(taxes[0], (0, 0))
        self.assertEqual(taxes[1][0], 240_000)
        self.assertAlmostEqual(taxes[1][1], 27_687.50, delta=1)

    def test_both_sold(self):
        homes = self.kim(_home("House", 240_000), _home("Cabin", 240_000, 2020))
        for month in (1, 6):  # the same month, and later in the year
            with self.subTest(month=month):
                sold = self.taxed(homes, _sell("House", 2027), _sell("Cabin", 2027, month))
                self.assertEqual(sold, {"House": 0, "Cabin": 240_000})
        self.assertEqual(
            self.taxed(homes, _sell("Cabin", 2027), _sell("House", 2027, 6)), {"Cabin": 240_000, "House": 0}
        )

    def test_a_second_home_that_became_the_main_one(self):
        homes = self.kim(_home("House", 200_000), _home("Cabin", 240_000, 2020))
        sold = self.taxed(homes, _sell("House", 2030, 6), _sell("Cabin", 2032, 5))
        self.assertEqual(sold, {"House": 0, "Cabin": 240_000})
        # Owned for 149 months, the first 125 as a second home (§121(b)(5)).
        sold = self.taxed(homes, _sell("House", 2030, 6), _sell("Cabin", 2032, 6))
        self.assertEqual(sold, {"House": 0, "Cabin": round(240_000 * 125 / 149, 2)})

    def test_the_limit_is_on_what_is_left_of_the_gain(self):
        # Two thirds of the 288 months are a second home's: 300,000 of 900,000 are left, and 250,000 is excluded. From 2002
        # to 2008 is not nonqualified use.
        homes = self.kim(_home("House", 0), _home("Cabin", 900_000, 2020))
        sold = self.taxed(homes, _sell("House", 2028), _sell("Cabin", 2032))
        self.assertEqual(sold["Cabin"], 650_000)
        homes = self.kim(_home("House", 0), _home("Cabin", 300_000, 2002))
        sold = self.taxed(homes, _sell("House", 2028), _sell("Cabin", 2032))
        self.assertEqual(sold["Cabin"], round(300_000 * 19 / 30, 2))

    def test_an_unknown_date(self):
        # The main home passes. A second home counts from the start of the run: 24 of 72 months.
        homes = self.kim(_home("House", 0, None), _home("Cabin", 240_000, None))
        self.assertEqual(self.taxed(self.kim(_home("House", 240_000, None)), _sell("House", 2026)), {"House": 0})
        sold = self.taxed(homes, _sell("House", 2028), _sell("Cabin", 2032))
        self.assertEqual(sold, {"House": 0, "Cabin": 80_000})

    def test_two_years_between_two_sales(self):
        # 26 CFR 1.121-2(b): the second home is the main one from its purchase on.
        for month, taxed in ((5, 240_000), (6, 0)):
            events = [_sell("House", 2027, 6), _buy("New", 240_000, 2027, 6), _sell("New", 2029, month)]
            with self.subTest(month=month):
                self.assertEqual(self.taxed(self.kim(_home("House", 200_000)), *events), {"House": 0, "New": taxed})

    def test_a_sale_without_a_gain_does_not_count(self):
        # Kim moves from Old to New, and sells New two years after its purchase, 18 months after Old.
        for gain, taxed in ((0, 0), (1, 240_000)):
            events = [_buy("New", 240_000, 2027, 1), _sell("Old", 2027, 7), _sell("New", 2029, 1)]
            with self.subTest(gain=gain):
                self.assertEqual(self.taxed(self.kim(_home("Old", gain)), *events), {"Old": 0, "New": taxed})

    def test_a_move(self):
        # The next home is bought before the last is sold: up to a year later that is a move, and it counts as the main
        # one from its purchase. Longer than that, it is a second home until the sale: 13 of 48 months.
        for month, taxed in ((1, 0), (2, round(240_000 * 13 / 48, 2))):
            events = [_buy("New", 240_000, 2027), _sell("House", 2028, month), _sell("New", 2031)]
            with self.subTest(month=month):
                self.assertEqual(self.taxed(self.kim(_home("House", 200_000)), *events), {"House": 0, "New": taxed})
        # A year in an apartment between the two.
        events = [_sell("House", 2027), _buy("New", 240_000, 2028), _sell("New", 2030)]
        self.assertEqual(self.taxed(self.kim(_home("House", 200_000)), *events), {"House": 0, "New": 0})

    def test_a_new_home_and_a_cabin(self):
        # The new home takes the place of the one sold within a year of its purchase, although the cabin is older.
        homes = self.kim(_home("House", 200_000), _home("Cabin", 240_000, 2020))
        for bought, taxed in (
            ((2026, 5), 240_000),
            ((2026, 6), 0),
            ((2027, 6), 0),
            ((2028, 6), 0),
            ((2028, 7), 240_000),
        ):
            events = [_buy("New", 240_000, *bought), _sell("House", 2027, 6), _sell("New", 2032, 6)]
            with self.subTest(bought=bought):
                self.assertEqual(self.taxed(homes, *events), {"House": 0, "New": taxed})
        # In the months between the two, the cabin was the main home.
        self.taxed(homes, _buy("New", 0, 2028, 1), _sell("House", 2027, 6), end=2029)
        cabin, new = (self.model.household.items[name] for name in ("Cabin", "New"))
        (kim,) = self.model.household.people.values()
        self.assertEqual(kim.main_homes[1:], [((2027, 6), cabin), ((2028, 1), new)])
        self.assertIs(kim.main_home, new)
        self.assertEqual(cabin.section_121_exclusion(), 0)

    def test_a_second_move(self):
        homes = self.kim(_home("House", 200_000), _home("Cabin", 240_000, 2020))
        events = [_sell("House", 2027), _buy("B", 240_000, 2027), _sell("B", 2029), _buy("C", 240_000, 2029, 6)]
        self.assertEqual(self.taxed(homes, *events, _sell("C", 2031, 6)), {"House": 0, "B": 0, "C": 0})

    def test_the_sizes_agree(self):
        """What is asked before a sale is what the sale excludes."""
        homes = self.kim(_home("House", 200_000), _home("Cabin", 240_000, 2020))
        self.taxed(homes, _sell("House", 2030, 6), end=2031)
        cabin = self.model.household.items["Cabin"]
        self.model.end_year = 2040
        for _ in range(6):
            self.model.step()
        expected = 240_000 * 25 / 150  # July 2032
        self.assertAlmostEqual(cabin.section_121_exclusion(), expected)
        self.assertAlmostEqual(cabin.sale_exclusions()["US"], expected)
        cabin.sell(0)
        (_, sale) = self.model.event_log.of_kind("home_sold")
        self.assertAlmostEqual(sale.details["taxable_gain"], 240_000 - expected)

    def test_a_household_saved_during_the_run(self):
        # The exclusion used on the house is kept with the person's tax history: none is left for two years.
        homes = self.kim(_home("House", 200_000), _home("Cabin", 240_000, 2020))
        self.taxed(homes, _sell("House", 2027), end=2027)
        again = build_model(HouseholdSpec.model_validate(spec_from_model(self.model).model_dump(mode="json")))
        self.assertEqual(self.model.household.items["Cabin"].section_121_exclusion(), 0)
        self.assertEqual(again.household.items["Cabin"].section_121_exclusion(), 0)


class TestACouple(_Sales):
    def couple(self, kim=400_000, lee=300_000, **options):
        return [_person("Kim", _home("Kims", kim, **options)), _person("Lee", _home("Lees", lee, 2018, **options))]

    def test_one_main_home(self):
        # Married before the run: the first spouse's home is the main one of both.
        self.assertEqual(self.taxed(self.couple(), _sell("Kims", 2027)), {"Kims": 0})
        self.assertEqual(self.taxed(self.couple(), _sell("Lees", 2027, person="Lee")), {"Lees": 300_000})

    def test_each_had_a_main_home_before_the_marriage(self):
        def taxed(*events):
            return self.taxed(self.couple(), _marry(2029), *events, married=False)

        # 26 CFR 1.121-2(a)(3)(ii): each one's own limit, on their own home (Example 3).
        lees = _sell("Lees", 2030, 6, "Lee")
        self.assertEqual(taxed(lees), {"Lees": 50_000})
        self.assertEqual(taxed(lees, _sell("Kims", 2030, 9)), {"Lees": 50_000, "Kims": 150_000})
        # Lee has used Kim's home for 24 months from January 2031 on, but has had an exclusion since.
        self.assertEqual(taxed(_sell("Kims", 2030, 12)), {"Kims": 150_000})
        self.assertEqual(taxed(_sell("Kims", 2031)), {"Kims": 0})
        self.assertEqual(taxed(lees, _sell("Kims", 2032, 5)), {"Lees": 50_000, "Kims": 150_000})
        self.assertEqual(taxed(lees, _sell("Kims", 2032, 6)), {"Lees": 50_000, "Kims": 0})
        # Lee's home was the main one for 24 of the last 60 months until January 2032.
        self.assertEqual(taxed(_sell("Lees", 2032, 1, "Lee")), {"Lees": 50_000})
        self.assertEqual(taxed(_sell("Lees", 2032, 2, "Lee")), {"Lees": 300_000})

    def test_the_first_spouse_moves_in(self):
        # Kim has no home, and lives in Lee's from the marriage on.
        people = [_person("Kim"), _person("Lee", _home("Lees", 400_000))]
        for sold, taxed in (((2030, 12), 150_000), ((2031, 1), 0)):
            events = [_marry(2029), _sell("Lees", *sold, "Lee")]
            with self.subTest(sold=sold):
                self.assertEqual(self.taxed(people, *events, married=False), {"Lees": taxed})


class TestTheHoldingPeriod(_Sales):
    """The gain on a home held for "not more than 1 year" is short-term (IRC §1222(1)), and on one from a decedent long-term
    however soon it is sold (§1223(9)). Months are whole, as for tax lots: twelve are over a year."""

    def terms(self, people, *events, year=2027, who="Kim", **options):
        """The short-term and the long-term gain on ``who``'s return for ``year``."""
        self.taxed(people, *events, **options)
        (filed,) = (r for r in self.model.tax_returns.values() if r.year == year and who in r.member_names)
        return round(filed.short_term_gains, 2), round(filed.long_term_gains, 2)

    def test_the_tax(self):
        self.taxed([_person("Kim")], _buy("New", 100_000, 2026, 2), _sell("New", 2026, 11), end=2026)
        (filed,) = self.model.tax_returns.values()
        # 100,000 less the standard deduction of 16,100: 10% of 12,400, 12% up to 50,400 and 22% of the other 33,500. As a
        # long-term gain it was 15% of what is over 49,450, 5,167.50.
        self.assertAlmostEqual(filed.federal_tax, 1_240 + 4_560 + 7_370, delta=1)

    def test_a_year(self):
        for month, gains in ((5, (100_000, 0)), (6, (0, 100_000))):
            with self.subTest(month=month):
                events = [_buy("New", 100_000, 2026, 6), _sell("New", 2027, month)]
                self.assertEqual(self.terms([_person("Kim")], *events), gains)

    def test_bought_before_the_run(self):
        # Only the year is known, and counts from January. Without one it was held for longer.
        for bought, gains in ((2026, (100_000, 0)), (2025, (0, 100_000)), (None, (0, 100_000))):
            with self.subTest(bought=bought):
                people = [_person("Kim", _home("House", 0), _home("Cabin", 100_000, bought))]
                self.assertEqual(self.terms(people, _sell("Cabin", 2026, 12), year=2026), gains)

    def test_netting(self):
        # A short-term gain takes up the loss carried forward like any other: 100,000 less 30,000.
        data = _household(_person("Kim"), events=[_buy("New", 100_000, 2026, 6), _sell("New", 2026, 12)])
        data["meta"]["end_year"] = 2026
        model = build_model(HouseholdSpec.model_validate(data))
        model.household.people["Kim"].capital_loss_carryforward = 30_000
        (filed,) = model.run().tax_returns.values()
        self.assertEqual((filed.short_term_gains, filed.long_term_gains), (70_000, 0))
        self.assertEqual(filed.short_term_gains_realized, 100_000)

    def test_a_loss_is_not_deducted(self):
        events = [_buy("New", -50_000, 2026, 6), _sell("New", 2026, 12)]
        self.assertEqual(self.terms([_person("Kim")], *events, year=2026), (0, 0))
        self.assertFalse([e for e in self.model.household.people["Kim"].income.entries if e.source == "home_sale"])

    def test_separate_returns(self):
        events = [_buy("New", 100_000, 2026, 6), _sell("New", 2026, 12)]
        separate = [{"election": "married_filing_separately", "person": "Kim"}]
        for who in ("Kim", "Lee"):
            with self.subTest(who=who):
                found = self.terms([_person("Kim"), _person("Lee")], *events, year=2026, who=who, elections=separate)
                self.assertEqual(found, (50_000, 0))

    def test_from_a_decedent(self):
        # The home changes in value after the death, at the end of the year.
        def home(**options):
            return [_event("buy_home", 2026, 3, person="Kim", down_payment=100_000, closing_cost_pct=0, home=options)]

        def bought(**options):
            return home(**_home("New", 0, None) | {"value_growth_pct": 50} | options)

        events = [_die("Kim", 2026, 6), _sell("New", 2027, 1, "Lee")]
        couple = [_person("Kim"), _person("Lee")]
        # All of the basis moved at the death: the home was Kim's alone, or community property.
        for options in ({"joint": False}, {"community_property": True}):
            with self.subTest(**options):
                self.assertEqual(self.terms(couple, *bought(**options), *events, who="Lee"), (0, 50_000))
        # Half of it did, and Lee bought the other half ten months before.
        found = self.terms(couple, *bought(community_property=False), *events, who="Lee")
        self.assertEqual(found, (50_000, 0))
        # An heir who is not the spouse.
        found = self.terms(couple, *bought(), *events, who="Lee", married=False)
        self.assertEqual(found, (0, 50_000))


class TestSeparateReturns(_Sales):
    """26 CFR 1.121-2(a)(2): "each taxpayer may exclude from gross income up to $250,000 of gain that is attributable to
    each taxpayer's interest in the property"."""

    SEPARATE = ({"election": "married_filing_separately", "person": "Kim"},)

    def gains(self, *people, events=None, year=2027, **options):
        """The taxable gain of the sale of Kims, and the AGI of each return with some."""
        sales = self.taxed(people, *(events or [_sell("Kims", 2027)]), **{"elections": self.SEPARATE} | options)
        found = self.model.tax_returns.values()
        return sales["Kims"], {"+".join(r.member_names): round(r.agi, 2) for r in found if r.year == year and r.agi}

    def couple(self, gain, **options):
        return [_person("Kim", _home("Kims", gain, **options)), _person("Lee")]

    def test_a_home_of_both(self):
        self.assertEqual(self.gains(*self.couple(400_000)), (0, {}))
        self.assertEqual(self.gains(*self.couple(500_000)), (0, {}))
        self.assertEqual(self.gains(*self.couple(700_000)), (200_000, {"Kim": 100_000, "Lee": 100_000}))
        # A joint return is as it was.
        self.assertEqual(self.gains(*self.couple(700_000), elections=()), (200_000, {"Kim+Lee": 200_000}))

    def test_a_home_of_one(self):
        self.assertEqual(self.gains(*self.couple(400_000, joint=False)), (150_000, {"Kim": 150_000}))

    def test_only_one_meets_the_tests(self):
        # Married for 23 months, Lee is taxed on their half; after 24 months each excludes $250,000.
        for sold, taxed in (((2028, 12), {"Kim": 50_000, "Lee": 300_000}), ((2029, 1), {"Kim": 50_000, "Lee": 50_000})):
            with self.subTest(sold=sold):
                events = [_marry(2027), _sell("Kims", *sold)]
                found = self.gains(*self.couple(600_000), events=events, married=False, year=sold[0])
                self.assertEqual(found, (sum(taxed.values()), taxed))

    def test_the_home_the_other_never_lived_in(self):
        # Kim has lived in their own home all along, so Kim's half of Lee's home is taxed. Lee's exclusion in June 2030 then
        # keeps Lee, not Kim, from one in January 2031, when Lee has used Kim's home for two years: 50,000 and 300,000.
        people = [_person("Kim", _home("Kims", 600_000)), _person("Lee", _home("Lees", 300_000, 2018))]
        events = [_marry(2029), _sell("Lees", 2030, 6, "Lee"), _sell("Kims", 2031)]
        found = self.gains(*people, events=events, married=False, year=2030)
        self.assertEqual(found, (350_000, {"Kim": 150_000}))
        found = self.gains(*people, events=events, married=False, year=2031)
        self.assertEqual(found, (350_000, {"Kim": 50_000, "Lee": 300_000}))
        # Without that sale both exclude $250,000.
        found = self.gains(*people, events=[events[0], events[2]], married=False, year=2031)
        self.assertEqual(found, (100_000, {"Kim": 50_000, "Lee": 50_000}))

    def test_a_home_of_less_than_two_years_and_a_loss(self):
        self.assertEqual(self.gains(*self.couple(100_000, bought=2026)), (100_000, {"Kim": 50_000, "Lee": 50_000}))
        self.assertEqual(self.gains(*self.couple(-50_000)), (0, {}))

    def test_each_has_their_own_last_sale(self):
        # Lee's gain of 2027 was excluded, so Lee has nothing for the couple's home until June 2029.
        people = [_person("Kim", _home("Kims", 400_000)), _person("Lee", _home("Lees", 1_000, joint=False))]
        for month, taxed in ((5, 200_000), (6, 0)):
            events = [_sell("Lees", 2027, 6, "Lee"), _marry(2027, 6), _sell("Kims", 2029, month)]
            with self.subTest(month=month):
                self.assertEqual(self.gains(*people, events=events, married=False)[0], taxed)

    def test_the_sizes_agree(self):
        def sizes(*people, events=(), married=True):
            self.taxed(people, *events, married=married, elections=self.SEPARATE, end=2027)
            home = self.model.household.items["Kims"]
            asked = home.section_121_exclusion()
            self.assertEqual(home.sale_exclusions()["US"], asked)
            gain = home.home_value - home.cost_basis
            home.sell(0)
            (sale,) = self.model.event_log.of_kind("home_sold")
            self.assertAlmostEqual(sale.details["taxable_gain"], max(0, gain - asked))
            return asked

        self.assertEqual(sizes(*self.couple(700_000)), 500_000)
        self.assertEqual(sizes(*self.couple(700_000, joint=False)), 250_000)
        # Lee has not used it for two years: Kim's half of the gain, or $250,000 of it.
        self.assertEqual(sizes(*self.couple(200_000), events=[_marry(2027)], married=False), 100_000)
        self.assertEqual(sizes(*self.couple(700_000), events=[_marry(2027)], married=False), 250_000)

    def test_the_year_of_a_death(self):
        # Sold in March; one of them dies in June, and has a final return with their half.
        for who in ("Kim", "Lee"):
            events = [_sell("Kims", 2027, 3), _die(who, 2027, 6)]
            with self.subTest(dies=who):
                found = self.gains(*self.couple(700_000), events=events)
                self.assertEqual(found, (200_000, {"Kim": 100_000, "Lee": 100_000}))
        # Sold after Lee's death it is all Kim's. Half of the basis moved to the value, and a surviving spouse excludes
        # $500,000 (§121(b)(4)): 650,000 less that.
        events = [_die("Lee", 2027, 3), _sell("Kims", 2027, 6)]
        couple = self.couple(1_300_000, community_property=False)
        self.assertEqual(self.gains(*couple, events=events), (150_000, {"Kim": 150_000}))


class TestAfterADeath(_Sales):
    """A home in one spouse's name keeps its basis when the other dies; the owner's death moves it to the value, so there
    only the exclusion is asked."""

    def left_with(self, people, *events, year, month=1, married=False):
        """The exclusion on Kim's home after ``month``."""
        self.taxed(people, *events, married=married, end=year - 1)
        self.model.end_year = year
        for _ in range(month):
            self.model.step()
        home = self.model.household.items["Kims"]
        return home.section_121_exclusion()

    def test_the_couples_maximum_for_two_years(self):
        people = [_person("Kim", _home("Kims", 600_000, joint=False)), _person("Lee")]
        self.assertEqual(self.taxed(people, _die("Lee", 2028, 3), _sell("Kims", 2030, 3)), {"Kims": 100_000})
        self.assertEqual(self.taxed(people, _die("Lee", 2028, 3), _sell("Kims", 2030, 4)), {"Kims": 350_000})
        # Lee had not used the home for two years "immediately before such date of death" (§121(b)(4)).
        events = [_marry(2027), _die("Lee", 2028, 6)]
        self.assertEqual(self.taxed(people, *events, _sell("Kims", 2029), married=False), {"Kims": 350_000})
        # In the year of the death there is a joint return, and Kim alone meets the use test.
        self.assertEqual(self.taxed(people, *events, _sell("Kims", 2028, 9), married=False), {"Kims": 350_000})

    def test_a_sale_before_the_death(self):
        # Lee's exclusion of 2027 keeps the couple from its maximum in May 2029, and so Kim after a death then.
        people = [_person("Kim", _home("Kims", 600_000, joint=False)), _person("Lee", _home("Lees", 1_000))]
        events = [_marry(2027), _sell("Lees", 2027, 6, "Lee"), _sell("Kims", 2030)]
        self.assertEqual(self.taxed(people, _die("Lee", 2029, 5), *events, married=False)["Kims"], 350_000)
        self.assertEqual(self.taxed(people, _die("Lee", 2029, 6), *events, married=False)["Kims"], 100_000)

    def test_the_time_of_the_deceased_counts(self):
        # 26 CFR 1.121-4(a)(2): Lee, twelve months in the home, has the years of Kim, who died.
        people = [_person("Kim", _home("Kims", 0)), _person("Lee")]
        events = [_marry(2028), _die("Kim", 2029, 2)]
        # On the joint return of 2029 both have met the use test; later Lee alone counts.
        self.assertEqual(self.left_with(people, *events, year=2029, month=2), 500_000)
        self.assertEqual(self.left_with(people, *events, year=2030), 250_000)

    def test_not_after_a_new_marriage(self):
        # §121(d)(2) is for "an unmarried individual".
        people = [_person("Kim", _home("Kims", 0)), _person("Lee"), _person("Pat")]
        events = [_event("marry", 2028, person="Kim", spouse="Lee"), _die("Kim", 2028, 6)]
        self.assertEqual(self.left_with(people, *events, year=2029), 250_000)
        lee, pat = (self.model.household.people[name] for name in ("Lee", "Pat"))
        lee.get_married(pat)
        self.assertEqual(self.model.household.items["Kims"].section_121_exclusion(), 0)

    def test_an_heir(self):
        # The home is Lee's from the death on: the main one if Lee has no other.
        people = [_person("Kim", _home("Kims", 0)), _person("Lee")]
        self.assertEqual(self.left_with(people, _die("Kim", 2027), year=2028, month=11), 0)
        self.assertEqual(self.left_with(people, _die("Kim", 2027), year=2028, month=12), 250_000)
        people[1]["housing"] = [_home("Lees", 0)]
        self.assertEqual(self.left_with(people, _die("Kim", 2027), year=2030), 0)


if __name__ == "__main__":
    unittest.main()
