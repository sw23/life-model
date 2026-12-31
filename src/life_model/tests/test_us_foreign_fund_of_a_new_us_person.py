# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The foreign fund of somebody who becomes a U.S. person.

* IRC §1296(l) and 26 CFR §1.1296-1(d)(5)(i): "solely for purposes of this section", the adjusted basis of what they own "on the first
  day of such taxable year" is "the greater of its fair market value or its adjusted basis on such first day". The model has the value
  as the year begins at the exchange rate of its first month.
* 26 CFR §1.1296-1(d)(5)(ii), Example: bought for $50, worth $100 on the first day and $110 at the year's end, and sold for $120: $10 is
  ordinary income in the first year and $10 at the sale, and "the remaining $50 of gain ... is long term capital gain".

The fund is worth CAD 800,000 throughout and cost CAD 100,000, $71,428.57. A U.S. dollar is 1.40 Canadian ones in 2026, 1.28 in January
2027, 1.25 in the rest of that year and 1.60 in 2028: $625,000 on the first day of 2027, $640,000 at its end and $500,000 in 2028.
"""

import unittest

import yaml

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..api import build
from ..jurisdiction import Jurisdiction
from ..spec import dumps, spec_from_model
from .stub_countries import register_stub_countries
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN
from .test_us_cross_border import _model, _person
from .test_us_foreign_fund_lots import lots, moving

CITIZEN = {"country": "US", "from": "2027-01"}
GREEN_CARD = {"country": "US", "kind": "permanent_resident", "from": "2027-01"}


def arriving(account: dict, status: "dict | None" = None, *, elected: int = 2027, **more) -> dict:
    """Pat, a Canadian, has the fund and becomes a U.S. person by ``status``, or by an election from ``elected`` with Robin, a citizen."""
    late = CANADIAN if status is None else ["CA", status]
    spec = moving(account, late=late, other=BOTH if status is None else CANADIAN, **more)
    if "died" not in more:
        spec["events"] = []
    if status is None:
        spec["tax_elections"] = [{"election": "nonresident_spouse_as_resident", "person": "robin", "from": elected}]
    spec["economy"]["fx"]["pairs"]["USD/CAD"]["paths"]["2027-01"] = 1.28
    return spec


class Case(unittest.TestCase):
    def run_of(self, model, *, sells: "tuple | None" = None) -> dict:
        """The income of each year's U.S. returns. ``sells``: ``(year, month, amount)`` of the fund that Pat sells."""
        if sells is not None:
            while (model.year, model.month) < sells[:2]:
                model.step()
            model.household.people["pat"].withdraw_from_brokerage_accounts(sells[2])
        found = dict.fromkeys(range(model.start_year, model.end_year + 1), 0.0)
        for one in model.run().tax_returns.values():
            if one.year in found:
                found[one.year] += one.total_income
        return found

    def incomes(self, spec: dict, **more) -> dict:
        return self.run_of(build(yaml.safe_dump(spec), seed=1, checks="strict"), **more)

    def assertYears(self, found: dict, *expected: float) -> None:
        self.assertEqual(len(found), len(expected))
        for (year, amount), hand in zip(sorted(found.items()), expected, strict=True):
            self.assertAlmostEqual(amount, hand, places=2, msg=str(year))


class TestTheFirstYear(Case):
    def test_each_way_of_becoming_one(self):
        """2027 has the rise since its first day, 15,000, and 2028 takes no more than that back of the fall of 140,000."""
        for status in (CITIZEN, GREEN_CARD, None):
            with self.subTest(status=status):
                self.assertYears(self.incomes(arriving(fund(800000, 100000), status)), 0, 15000, -15000)

    def test_later_in_the_year(self):
        """The first day of the taxable year, not of the citizenship."""
        found = self.incomes(arriving(fund(800000, 100000), {**CITIZEN, "from": "2027-08"}))
        self.assertYears(found, 0, 15000, -15000)

    def test_the_first_year_of_a_run(self):
        """An election from 2026, the year the run starts in: worth $571,428.57 on its first day and in December."""
        self.assertYears(self.incomes(arriving(fund(800000, 100000), elected=2026)), 0, 68571.43, -68571.43)

    def test_somebody_who_was_one_before(self):
        """The whole rise, as the run has no returns from before it."""
        self.assertYears(self.incomes(arriving(fund(800000, 100000), elected=2020)), 500000, 68571.43, -140000)

    def test_a_lot_worth_less_than_it_cost(self):
        """Its cost, $700,000 at 1.40, is the greater: no income as it rises from 625,000 to 640,000."""
        self.assertYears(self.incomes(arriving(lots((800000, 980000, 2020)), CITIZEN)), 0, 0, 0)

    def test_a_lot_bought_in_the_year(self):
        """What was not owned on the first day has its cost. CAD 80,000 bought in March 2027 for $64,000 is worth that in December."""
        model = build(yaml.safe_dump(arriving(fund(800000, 100000), CITIZEN)), seed=1)
        while (model.year, model.month) < (2027, 3):
            model.step()
        (account,) = model.registries.brokerage_accounts.get_all_items()
        account.deposit(80000)
        self.assertYears(self.run_of(model), 0, 15000, -15000)

    def test_somebody_who_moves(self):
        """Sam, of the stub country ZY, moves to the U.S. in June 2027 with a fund there that has doubled and stays as it is: by a dated
        residence, or by a move the year begins without."""
        register_stub_countries(self)
        for dated in (True, False):
            with self.subTest(dated=dated):
                model = _model(2026, 2028)
                there = Jurisdiction("US", "TX")
                sam = _person(
                    model, "Sam", country="ZY", citizenships=["ZY"], residency=[("2027-06", there)] if dated else None
                )
                BankAccount(sam, balance=100_000, interest_pct=0.0)
                BrokerageAccount(
                    sam,
                    lots=[Lot(200_000, 100_000, "2020-01")],
                    growth_pct=0.0,
                    dividend_yield_pct=0.0,
                    jurisdiction="ZY",
                    currency="USD",
                )
                while not dated and (model.year, model.month) < (2027, 6):
                    model.step()
                if not dated:
                    sam.move(there)
                self.assertYears(self.run_of(model), 0, 0, 0)


class TestTheRiseFromBefore(Case):
    def test_a_sale(self):
        """CAD 200,000, a quarter, sold in March 2028 for $125,000. Its basis of §1296 is 160,000, with 3,750 included: an ordinary loss of 3,750.
        For the sale the basis is 71,428.57 / 4 + 3,750 = 21,607.14, a gain of 103,392.86 in all, so 107,142.86 is capital gain. The rest
        falls from 480,000 to 375,000 and takes back the 11,250 included of it."""
        spec = arriving(fund(800000, 100000), CITIZEN)
        self.assertYears(self.incomes(spec, sells=(2028, 3, 200000)), 0, 15000, -3750 + 107142.86 - 11250)

    def test_it_is_a_long_term_capital_gain(self):
        model = build(yaml.safe_dump(arriving(fund(800000, 100000), CITIZEN)), seed=1, checks="strict")
        self.run_of(model, sells=(2028, 3, 200000))
        gains = [one.long_term_gains for one in model.tax_returns.values() if one.year == 2028]
        self.assertAlmostEqual(sum(gains), 107142.86, places=2)

    def test_a_death(self):
        """Pat dies in June 2028: Robin, by the election a citizen's spouse, has both bases (§1296(i)). The value of 500,000 is less than the
        640,000 of §1296 and more than the 86,428.57 of a sale. Nothing is included in 2028."""
        spec = arriving(fund(800000, 100000), died=(2028, 6))
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        self.assertYears(self.run_of(model), 0, 15000, 0)
        (account,) = model.registries.brokerage_accounts.get_all_items()
        from ..countries.us.foreign_funds import marks

        (mark,) = marks(account, account.lots[0], model.household.people["robin"], 1.0)
        self.assertAlmostEqual(mark.basis, 500000, places=2)
        self.assertAlmostEqual(mark.basis - mark.before, 86428.57, places=2)

    def test_a_saved_household(self):
        """Saved before, within and after the first year: each year from then on is that of the run that goes on, also with a sale."""
        for joint in (False, True):
            spec = arriving(fund(800000, 100000, joint=joint), CITIZEN)
            whole = self.incomes(spec, sells=(2028, 3, 200000))
            self.assertGreater(whole[2028], 40000)
            for months in (6, 12, 18, 24):
                with self.subTest(joint=joint, months=months):
                    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                    for _ in range(months):
                        model.step()
                    again = build(dumps(spec_from_model(model)), seed=1)
                    found = self.run_of(again, sells=(2028, 3, 200000))
                    for year in (2027, 2028):
                        if year in found:
                            self.assertAlmostEqual(found[year], whole[year], places=2, msg=str(year))


if __name__ == "__main__":
    unittest.main()
