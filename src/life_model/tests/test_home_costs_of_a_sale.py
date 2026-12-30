# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Mortgage interest and property tax in the year a home is bought or sold, and the one debt limit of a return.

A seller deducts the interest paid up to the sale (IRS Pub. 936, "Sale of home"). The property tax of the year of a sale is
the seller's for the days before it and the buyer's from it on (IRC §164(d)(1)). No more than $750,000 ($375,000 on a
separate return) is acquisition debt "for any period" (§163(h)(3)(B)(ii) and (F)(i)(II)): two loans one after the other do
not add up, and a couple's loans on a joint return do. Debt from before December 16, 2017 keeps a limit of $1,000,000 and
lowers the limit for the rest (§163(h)(3)(F)(i)(IV)).

Kim's home costs $12,000 a year of property tax and has a mortgage of $600,000 at 6%, taken out in December 2024. A sale
in July comes after six payments. A loan taken out in July is first paid in August.
"""

import unittest

from ..checks import assert_conservation
from ..countries.us.tax_system import US_TAX_SYSTEM
from ..debt.heloc import HomeEquityLine
from ..housing.home import Home, HomeExpenses, HomePurchase, Mortgage
from ..lifeevents import LifeEvent
from ..tax.income import IncomeType
from .test_home_costs_of_a_decedent import AFTER, BEFORE, _Home, interest, tax_of_a_single_return


class _Moves(_Home):
    def couple(self, *, separate=False, **options):
        """Kim and Lee, with nobody dying."""
        people = self.household(**options)
        self.events = []
        if separate:
            self.separate()
        return people

    def sell(self, house, month=7):
        self.events.append(LifeEvent(2026, f"sale {month}", house.sell, month=month))

    def buy(self, person, amount=500_000, month=7):
        def purchase():
            expenses = HomeExpenses(self.model, property_tax_annual=12_000, property_tax_growth_pct=0)
            loan = Mortgage(original_amount=amount, term_years=30, rate_pct=6)
            down = HomePurchase(down_payment=1_000_000 - amount)
            Home(person, "New", 1_000_000, value_growth_pct=0, mortgage=loan, expenses=expenses, purchase=down)

        self.events.append(LifeEvent(2026, f"purchase {month}", purchase, month=month))


class TestASale(_Moves):
    def test_the_seller_deducts_what_they_paid(self):
        kim, _lee = self.couple(heir="child")
        self.sell(self.home(kim))
        kim.income.add(IncomeType.ORDINARY, 120_000)
        self.assertEqual(self.file(), {"Kim": (round(BEFORE, 2), 6_000), "Lee": (0, 0)})
        self.assertAlmostEqual(self.filed["Kim"].federal_tax, tax_of_a_single_return(BEFORE + 6_000), places=0)

    def test_joint_and_separate_returns(self):
        for separate, expected in ((False, {"Kim+Lee": (BEFORE, 6_000)}), (True, {"Kim": None, "Lee": (0, 0)})):
            with self.subTest(separate=separate):
                kim, _lee = self.couple(separate=separate)
                self.sell(self.home(kim))
                # On a separate return 375,000 is the limit: six months at 6% are 11,250.
                expected = {name: part or (11_250, 6_000) for name, part in expected.items()}
                self.assertEqual(self.file(), {name: (round(i, 2), tax) for name, (i, tax) in expected.items()})

    def test_a_home_equity_line_repaid_from_the_price(self):
        kim, _lee = self.couple()
        house = self.home(kim, amount=100_000)
        HomeEquityLine(kim, home=house, credit_limit=50_000, balance=50_000, rate_pct=6, improvement_balance=50_000)
        self.sell(house)
        self.assertEqual(self.file()["Kim+Lee"], (round(interest(13, 18, 100_000) + 1_500, 2), 6_000))

    def test_the_next_year_has_none(self):
        kim, _lee = self.couple(end=2027)
        self.sell(self.home(kim))
        self.file()
        (later,) = [r for r in self.model.run().tax_returns.values() if r.year == 2027]
        self.assertEqual((later.itemized_components["mortgage_interest"], later.itemized_components["salt"]), (0, 0))

    def test_a_sale_before_the_run(self):
        kim, _lee = self.couple()
        self.home(kim).sell()
        self.assertEqual(self.file(), {"Kim+Lee": (0, 0)})


class TestASaleAndADeath(_Home):
    def test_the_seller_dies_later_in_the_year(self):
        for heir, name in (("child", "Kim"), ("spouse", "Kim+Lee")):
            with self.subTest(heir=heir):
                kim, _lee = self.household(heir=heir, dies=9)
                house = self.home(kim)
                self.events.append(LifeEvent(2026, "sale", house.sell, month=7))
                self.assertEqual(self.file()[name], (round(BEFORE, 2), 6_000))

    def test_the_heir_sells(self):
        for heir, expected in (
            ("child", {"Kim": (BEFORE, 6_000), "Lee": (interest(19, 21), 3_000)}),
            ("spouse", {"Kim+Lee": (interest(13, 21), 9_000)}),
        ):
            with self.subTest(heir=heir):
                kim, _lee = self.household(heir=heir)
                house = self.home(kim)
                self.events.append(LifeEvent(2026, "sale", house.sell, month=10))
                self.assertEqual(self.file(), {name: (round(i, 2), tax) for name, (i, tax) in expected.items()})

    def test_a_home_bought_in_the_year_of_the_death(self):
        # Bought in April, taken over in July: three months of tax each way, and the seller's three are nobody's here.
        kim, _lee = self.household(heir="child")
        _Moves.buy(self, kim, month=4)
        self.events.sort(key=lambda event: event.month)
        expected = {"Kim": (interest(1, 2, 500_000), 3_000), "Lee": (interest(3, 8, 500_000), 6_000)}
        self.assertEqual(self.file(), {name: (round(i, 2), tax) for name, (i, tax) in expected.items()})


class TestAPurchase(_Moves):
    def test_the_buyer_deducts_the_tax_from_the_purchase_on(self):
        kim, _lee = self.couple()
        self.buy(kim)
        self.assertEqual(self.file()["Kim+Lee"], (round(interest(1, 5, 500_000), 2), 6_000))

    def test_a_move_in_one_month(self):
        kim, _lee = self.couple()
        self.sell(self.home(kim))
        self.buy(kim)
        self.assertEqual(self.file()["Kim+Lee"], (round(BEFORE + interest(1, 5, 500_000), 2), 12_000))

    def test_the_next_year_has_all_of_it(self):
        kim, _lee = self.couple(end=2027)
        self.buy(kim)
        self.file()
        (later,) = [r for r in self.model.run().tax_returns.values() if r.year == 2027]
        self.assertEqual(later.itemized_components["salt"], 12_000)


class TestTheLimitInAYearWithTwoHomes(_Moves):
    def test_two_loans_under_the_limit_one_after_the_other(self):
        kim, _lee = self.couple()
        self.sell(self.home(kim, amount=700_000))
        self.buy(kim, 700_000)
        paid = interest(13, 18, 700_000) + interest(1, 5, 700_000)
        self.assertEqual(self.file()["Kim+Lee"][0], round(paid, 2))

    def test_only_the_months_over_the_limit_are_cut(self):
        # Six months of 750,000 at 6%, then a loan of 500,000 that is all within the limit.
        kim, _lee = self.couple()
        self.sell(self.home(kim, amount=1_000_000))
        self.buy(kim, 500_000)
        self.assertEqual(self.file()["Kim+Lee"][0], round(22_500 + interest(1, 5, 500_000), 2))

    def test_both_homes_for_some_months(self):
        # The old loan alone in January to July; both loans in August and September, 750,000 at 6%; then the new one.
        kim, _lee = self.couple()
        self.buy(kim, 700_000)
        self.sell(self.home(kim, amount=700_000), month=10)
        paid = interest(13, 19, 700_000) + 2 * 3_750 + interest(3, 5, 700_000)
        self.assertEqual(self.file()["Kim+Lee"][0], round(paid, 2))


class TestTheLimitOfAReturn(_Moves):
    def two_loans(self, *, separate=False, old=False):
        kim, lee = self.couple(separate=separate)
        self.homes = [self.home(lee, amount=700_000)]
        if old:
            # The balance after 120 payments is 501,429: ten years of a loan of 600,000 from December 2015.
            expenses = HomeExpenses(self.model, property_tax_annual=0)
            loan = Mortgage(original_amount=600_000, origination="2015-12", term_years=30, rate_pct=6)
            self.homes.insert(0, Home(kim, "Old", 1_500_000, value_growth_pct=0, mortgage=loan, expenses=expenses))
        else:
            self.homes.insert(0, self.home(kim, amount=700_000))
        return kim, lee

    def test_a_joint_return_has_one(self):
        self.two_loans()
        # 750,000 at 6%, for both loans together.
        self.assertEqual(self.file()["Kim+Lee"][0], 45_000)

    def test_separate_returns_have_half_each(self):
        self.two_loans(separate=True)
        self.assertEqual([part for part, _ in self.file().values()], [22_500, 22_500])

    def test_one_loan_from_before_the_change_of_the_limit(self):
        # The old loan counts in full (under 1,000,000) and leaves 750,000 less its balance for the new one: together
        # 750,000. With the old loan alone over 750,000, nothing is left for the new one.
        self.two_loans(old=True)
        self.assertEqual(self.file()["Kim+Lee"][0], 45_000)

    def test_each_part_of_the_return_adds_up(self):
        kim, lee = self.two_loans()
        found = {}

        def ask():
            for person, home in zip((kim, lee), self.homes, strict=True):
                found[home] = US_TAX_SYSTEM.housing_items(home, person, 2026).deductible_interest
                found[person] = US_TAX_SYSTEM.housing_items(None, person, 2026).deductible_interest

        self.events.append(LifeEvent(2026, "ask", ask, month=12))
        self.file()
        # Eleven months at the start of December.
        self.assertAlmostEqual(sum(found[home] for home in self.homes), 750_000 * 0.06 * 11 / 12, places=2)
        self.assertEqual([found[home] for home in self.homes], [found[kim], found[lee]])

    def test_the_year_of_a_death(self):
        # One joint return, whoever died: the survivor has both loans from July on.
        for separate, expected in ((False, {"Kim+Lee": 45_000}), (True, {"Kim": 11_250, "Lee": 22_500})):
            with self.subTest(separate=separate):
                kim, lee = self.household()
                if separate:
                    self.separate()
                for person in (kim, lee):
                    self.home(person, amount=700_000)
                self.assertEqual({name: part for name, (part, _) in self.file().items()}, expected)

    def test_all_of_the_interest_of_loans_within_the_limit(self):
        kim, lee = self.couple()
        for person in (kim, lee):
            self.home(person, amount=300_000)
        self.assertEqual(self.file()["Kim+Lee"][0], round(2 * interest(13, 24, 300_000), 2))
        self.assertEqual(round(BEFORE + AFTER, 2), round(2 * interest(13, 24, 300_000), 2))
        assert_conservation(self.model)


if __name__ == "__main__":
    unittest.main()
