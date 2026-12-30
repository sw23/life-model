# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Whose a couple's excess charitable contributions are, once they no longer file jointly.

26 CFR §1.170A-10(d)(4): the unused excess of a joint return is divided in proportion to the excess each spouse would
have had on a separate return of the year of the gift (i); the deceased's part can be used on the joint return for the
year of the death, and by nobody after it (iii).

The regulation's example, at its limit of 50%: H gives 37,000 of 50,000 (excess 12,000) and W 28,000 of 40,000 (excess
8,000). Of the 10,000 left after two years, 6,000 is H's and 4,000 is W's.
"""

import unittest

from ..charity.donation import Donation, DonationType
from ..checks import assert_conservation
from ..countries.us.profile import us_profile
from ..countries.us.tax.deductions import settle_charitable_carryforwards
from ..countries.us.tax.federal import FilingStatus
from ..lifeevents import LifeEvent
from ..tax.income import IncomeType
from .test_costs_of_a_decedent import _Household


class TestTheRegulationsExample(_Household):
    """H and W with the contribution bases and gifts of the example, for a limit of 50% and no floor."""

    def setUp(self):
        self.h, self.w = self.household(end=2028)
        self.config = self.model.config_for_year(2026)
        self.config.tax.federal.charitable.cash_agi_limit_percent = 50
        self.config.tax.federal.charitable.floor_first_year = None  # the example is of 1970
        for person, base, given in ((self.h, 50_000, 37_000), (self.w, 40_000, 28_000)):
            person.income.add(IncomeType.ORDINARY, base)
            Donation(person, "Church", given).cash_given_this_year = given

    def carried(self) -> list[float]:
        return [sum(amount for _, amount in us_profile(p).charitable_carryforwards) for p in (self.h, self.w)]

    def test_the_excess_of_the_year(self):
        settle_charitable_carryforwards([self.h, self.w], 90_000, 2026, self.config)
        self.assertEqual([round(x, 6) for x in self.carried()], [12_000, 8_000])

    def test_what_later_joint_returns_leave(self):
        settle_charitable_carryforwards([self.h, self.w], 90_000, 2026, self.config)
        for donation in [*self.h.donations, *self.w.donations]:
            donation.cash_given_this_year = 0
        settle_charitable_carryforwards([self.w, self.h], 6_000, 2027, self.config)  # 3,000 deducted
        settle_charitable_carryforwards([self.h, self.w], 14_000, 2028, self.config)  # 7,000 deducted
        self.assertEqual([round(x, 6) for x in self.carried()], [6_000, 4_000])


class _Couple(_Household):
    def run_couple(self, giver, *, amount=200_000, incomes=(120_000, 0), kind=DonationType.CASH, death=2026):
        """Kim and Lee, one of whom gives in January 2026; Kim dies in July of ``death``; Lee has 120,000 a year after."""
        kim, lee = self.household(end=2028)
        self.events = [LifeEvent(death, "death", kim.die, month=7)]
        donor = {"kim": kim, "lee": lee}[giver]
        if kind is DonationType.STOCK:
            from ..account.brokerage import BrokerageAccount, Lot

            shares = Lot(amount, amount / 4, 2015)
            BrokerageAccount(donor, company="Broker", lots=[shares], growth_pct=0, dividend_yield_pct=0)
        Donation(donor, "Shelter", amount, donation_type=kind, end_year=2026)
        for person, income in zip((kim, lee), incomes, strict=True):
            person.income.add(IncomeType.ORDINARY, income)
        for year in (2027, 2028):
            self.events.append(LifeEvent(year, "income", lee.income.add, IncomeType.ORDINARY, 120_000, month=1))
        self.returns = {r.year: r for r in self.run_model().tax_returns.values()}
        assert_conservation(self.model)
        return kim, lee

    def deducted(self, line="charity") -> list[float]:
        return [round(self.returns[year].itemized_components.get(line, 0), 2) for year in (2026, 2027, 2028)]


class TestAfterADeath(_Couple):
    # 60% of 120,000 is 72,000, less 0.5% of 120,000: 71,400 is deducted on the joint return.
    def test_the_deceaseds_excess_ends_with_the_year(self):
        self.run_couple("kim")
        self.assertEqual(self.deducted(), [71_400, 0, 0])

    def test_the_survivors_own_excess_goes_on(self):
        # 200,000 - 72,000 + 600 = 128,600 carried: 72,000 in 2027, 56,600 in 2028, each less 600.
        self.run_couple("lee")
        self.assertEqual(self.deducted(), [71_400, 71_400, 56_000])

    def test_a_carryover_is_used_on_the_joint_return_of_the_death(self):
        # Given in 2026, death in 2027: the joint return of 2027 still takes 72,000 of Kim's 128,600, less 600.
        self.run_couple("kim", death=2027)
        self.assertEqual(self.deducted(), [71_400, 71_400, 0])

    def test_shares(self):
        # 30% of 120,000 is 36,000, less 600; Lee's own 64,600 goes on, Kim's does not.
        self.run_couple("kim", amount=100_000, kind=DonationType.STOCK)
        self.assertEqual(self.deducted("charity_noncash"), [35_400, 0, 0])
        self.run_couple("lee", amount=100_000, kind=DonationType.STOCK)
        self.assertEqual(self.deducted("charity_noncash"), [35_400, 35_400, 28_000])

    def test_a_couple_with_incomes_of_their_own(self):
        # Separate returns: Kim, 100,000 of income, could deduct 60,000 of 200,000. Nothing of the excess is Lee's.
        self.run_couple("kim", incomes=(100_000, 100_000))
        self.assertEqual(self.deducted(), [119_000, 0, 0])


class TestAfterADivorce(_Couple):
    def test_each_keeps_their_own_excess(self):
        for giver in ("kim", "lee"):
            with self.subTest(giver=giver):
                kim, lee = self.household(end=2026)
                self.events = []
                Donation({"kim": kim, "lee": lee}[giver], "Shelter", 200_000)
                kim.income.add(IncomeType.ORDINARY, 120_000)
                self.run_model()
                carried = {p.name: us_profile(p).charitable_carryforwards for p in (kim, lee)}
                other = {"kim": lee, "lee": kim}[giver]
                self.assertEqual(carried[other.name], [])
                self.assertEqual(us_profile(kim).filing_status, FilingStatus.MARRIED_FILING_JOINTLY)
                self.assertAlmostEqual(carried[giver.title()][0][1], 128_600)


if __name__ == "__main__":
    unittest.main()
