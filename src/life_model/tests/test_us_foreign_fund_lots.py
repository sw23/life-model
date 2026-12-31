# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A U.S. person's fund outside the U.S. under mark-to-market (IRC §1296), lot by lot, in dollars, while the exchange rate moves.

* 26 CFR §1.1296-1(c)(5): "In the case in which a United States person purchased or acquired shares of stock in a PFIC at different
  prices, the rules of this section shall be applied in a manner consistent with the rules of § 1.1012-1": lot by lot (Example 6).
* §1296(a)(2), (d): a fall is deducted up to the "unreversed inclusions with respect to such stock".
* 26 CFR §1.1296-1(c)(4): a loss on a sale is ordinary up to them, and a capital loss beyond.
* §1296(i): the taker of a U.S. person's fund has the decedent's adjusted basis, or the value if less.
* §1291(e)(2), §1014: a non-resident alien's has its value, but for a joint account that passes to the survivor (§1014(b)(9), §2103).

A U.S. dollar is 1.40 Canadian ones in 2026, 1.25 in 2027 and 1.60 in 2028. The fund is worth CAD 800,000 throughout and cost CAD 100,000:
$571,428.57, $640,000 and $500,000, for $71,428.57.
"""

import copy
import unittest
import warnings

import yaml

from ..account.bank import BankAccount
from ..account.brokerage import BrokerageAccount, Lot
from ..api import build
from ..countries.us.income_rules import net_investment_income
from ..cross_border.moves import lot_cost
from ..jurisdiction import Jurisdiction
from ..tax.income import IncomeEntry, IncomeType, preserved_income
from .stub_countries import register_stub_countries
from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, us_returns
from .test_us_cross_border import _model, _person
from .test_us_funds_at_a_death import household

RATES = {2026: 1.40, 2027: 1.25, 2028: 1.60}


def moving(*accounts: dict, late: list = BOTH, other: list = BOTH, died: tuple = (2027, 6), **more) -> dict:
    """The household of ``test_us_funds_at_a_death`` with money enough for everything, and a dollar that moves."""
    spec = household(late, other, *accounts, died=died, **more)
    spec["people"][0]["accounts"][0]["balance"] = 1000000
    pair = spec["economy"]["fx"]["pairs"]["USD/CAD"]
    pair |= {"mode": "path", "paths": {f"{year}-{m:02}": rate for year, rate in RATES.items() for m in range(1, 13)}}
    return spec


def with_kim(spec: dict, dies: tuple) -> dict:
    """The same with Kim, a citizen of both countries and Robin's heir, and the month Robin dies in."""
    kim = copy.deepcopy(spec["people"][1])
    kim |= {"id": "kim", "name": "Kim", "citizenship": BOTH}
    kim["accounts"][0] |= {"id": "kim_bank"}
    spec["people"].append(kim)
    spec["meta"]["accepted_warnings"].append("unmarried_adults")
    spec["events"].append({"action": "die", "person": "robin", "at": {"year": dies[0], "month": dies[1]}})
    return spec


def lots(*given: tuple) -> dict:
    """A fund with these ``(value, cost, year)`` lots, in the order they are sold in."""
    held = [{"value": value, "cost_basis": cost, "acquired_year": year} for value, cost, year in given]
    return fund(0, 0, lots=held)


class Case(unittest.TestCase):
    def incomes(self, spec: dict, sells: "float | None" = None) -> dict:
        """The total income of each U.S. return by person and year. With ``sells``, Pat sells that much of the fund in March 2027."""
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        if sells is not None:
            while (model.year, model.month) < (2027, 3):
                model.step()
            (account,) = model.registries.brokerage_accounts.get_all_items()
            before = account.balance
            model.household.people["pat"].withdraw_from_brokerage_accounts(sells)
            self.assertAlmostEqual(before - account.balance, sells, places=2)
        result = model.run()
        return {key: one.total_income for key, one in us_returns(model, result).items()}

    def by_year(self, spec: dict, sells: "float | None" = None) -> dict:
        found = self.incomes(spec, sells)
        return {year: sum(amount for (_, y), amount in found.items() if y == year) for year in RATES}

    def assertYears(self, found: dict, *expected: float) -> None:
        for (year, amount), hand in zip(sorted(found.items()), expected, strict=True):
            self.assertAlmostEqual(amount, hand, delta=0.05, msg=str(year))


class TestTwoDeaths(Case):
    def test_two_citizens_who_die_in_one_year(self):
        """The fund has risen by $500,000 at the end of 2026, by 68,571.43 in 2027, and lost 140,000 in 2028: Kim has all that was on
        nobody's return, whoever held it when, and what the late two had included is no deduction of Kim's."""
        for joint in (False, True):
            for died, hand in ((2026, (500000, 68571.43, -140000)), (2027, (500000, 68571.43, -68571.43))):
                with self.subTest(joint=joint, died=died):
                    spec = with_kim(moving(fund(800000, 100000, joint=joint), died=(died, 3)), (died, 8))
                    self.assertYears(self.by_year(spec), *hand)

    def test_a_canadian_spouse_in_between(self):
        """Robin was a non-resident alien throughout: Kim starts from the value at Robin's death, and has no inclusion to take back."""
        for dies, hand in (((2026, 8), (0, 68571.43, -68571.43)), ((2027, 8), (0, 0, 0))):
            with self.subTest(dies=dies):
                spec = with_kim(moving(fund(800000, 100000), other=CANADIAN, died=(2026, 3)), dies)
                self.assertYears(self.by_year(spec), *hand)


class TestADeathAtAnotherRate(Case):
    def test_what_a_nonresident_alien_leaves(self):
        for heir in ("heir", "spouse"):
            with self.subTest(heir=heir):
                spec = moving(fund(800000, 100000), late=CANADIAN, heir=heir)
                self.assertYears(self.by_year(spec), 0, 0, 0)

    def test_somebody_treated_as_a_resident_before(self):
        """Pat, a Canadian, was treated as a U.S. resident until 2026 (§6013(g)), so was no non-resident alien at all times: Robin goes on
        from the adjusted basis."""
        spec = moving(fund(800000, 100000), late=CANADIAN)
        election = {"election": "nonresident_spouse_as_resident", "person": "robin", "from": 2020, "until": 2026}
        spec["tax_elections"] = [election]
        returns = build(yaml.safe_dump(spec), seed=1, checks="strict").run().tax_returns.values()
        found = {year: [one.total_income for one in returns if one.year == year] for year in RATES}
        self.assertEqual(found[2027][1:], [0])  # (Pat's own for 2027, when Pat is a non-resident alien again)
        self.assertYears({year: amounts[0] for year, amounts in found.items()}, 500000, 68571.43, -68571.43)

    def test_the_half_a_survivor_takes(self):
        """26 CFR §1.1014-2(b)(2): the paragraph on what is acquired by form of ownership "does not include property not includible in the
        decedent's gross estate such as property not situated in the United States acquired from a nonresident who is not a citizen of
        the United States". Robin's own half has 250,000 in 2026 and 34,285.71 in 2027, and Pat's, at its cost of 35,714.29 to the
        value of 320,000, 284,285.71. The 140,000 of 2028 are within what Robin included. Community property is no other case
        (§1014(b)(6): "if at least one-half of the whole of the community interest in such property was includible")."""
        for more in ({}, {"community_property": True}):
            with self.subTest(more=more):
                spec = moving(fund(800000, 100000, joint=True, **more), late=CANADIAN)
                self.assertYears(self.by_year(spec), 250000, 318571.43, -140000)

    def test_what_a_citizen_leaves(self):
        """The exchange gain since the last inclusion is the taker's, once."""
        for heir in ("heir", "spouse"):
            with self.subTest(heir=heir):
                self.assertYears(
                    self.by_year(moving(fund(800000, 100000), heir=heir)), 500000, 68571.43, -68571.43
                )  # fmt: skip

    def test_community_property(self):
        """§1014(b)(6): Robin's own half has its value of 320,000 at the death for its basis, so the rise of 34,285.71 since the last
        inclusion is nobody's; Pat's half goes on from 285,714.29 (§1296(i)). In 2028 each half falls by 70,000: Robin included
        250,000 of the one before, and 34,285.71 of the other."""
        joint = {"joint": True, "community_property": True}
        self.assertYears(self.by_year(moving(fund(800000, 100000, **joint))), 500000, 34285.71, -104285.71)


class TestTheLesserValue(Case):
    def test_a_rise_after_a_fall(self):
        """§1296(i), "or, if lesser": Pat's basis is 571,428.57 after 2026, and the fund is worth $400,000 at the death in June 2027, for a
        dollar at 2.00. Robin starts from that, so 2027 has 240,000 as it is worth 640,000 in December, and 2028 takes back 140,000."""
        for joint in (False, True):
            with self.subTest(joint=joint):
                spec = moving(fund(800000, 100000, joint=joint))
                spec["economy"]["fx"]["pairs"]["USD/CAD"]["paths"]["2027-06"] = 2.0
                # Of a joint fund Robin's own half rises from 285,714.29 to 320,000, and Pat's from 200,000.
                self.assertYears(self.by_year(spec), 500000, 154285.71 if joint else 240000, -140000)

    def test_the_engines_basis_of_a_nonresidents_half(self):
        """The cost of the half that passes by survivorship from a Canadian stays in the engine's own lots too, as the U.S. gives it no
        step-up (§1014(b)(9), §2103): 100,000 for a U.S. return's figures, whoever asks. What Pat leaves by will has its value."""
        for joint in (True, False):
            with self.subTest(joint=joint):
                spec = moving(fund(800000, 100000, joint=joint), late=CANADIAN)
                model = build(yaml.safe_dump(spec), seed=1, checks="strict")
                model.run()
                (account,) = model.registries.brokerage_accounts.get_all_items()
                self.assertAlmostEqual(account.cost_basis, 100000 if joint else 800000, places=2)


class TestLotsApart(Case):
    GAIN, LOSS = (400000, 50000), (400000, 700000)

    def test_a_lot_below_its_cost(self):
        """In dollars, 26 CFR §1.1296-1(c)(7) Example 6, with 10,000 shares a lot: at $8 a share, 30,000 on the lot bought at $5, and no deduction
        for the one bought at $10. A year later they have lost a tenth: 8,000 come off the first alone."""
        spec = moving(lots((80000, 50000, 2010), (80000, 100000, 2015)), late=BOTH, died=(2028, 12), heir="heir")
        account = spec["people"][0]["accounts"][-1]
        self.assertEqual(account["id"], "fund")
        account["currency"] = "USD"
        self.assertYears(self.by_year(spec), 30000, 0, 0)
        account["growth_pct"] = -10
        self.assertYears(self.by_year(spec), 22000, -7200, 0)

    def test_a_sale_before_a_death(self):
        """2026 has 285,714.29 less 35,714.29 on the one lot, and nothing of the other. March 2027 sells CAD 300,000 of the first in order,
        for $240,000, and Pat dies in November.

        * The lot that has risen: less three quarters of 285,714.29, the last return has 25,714.29. Robin has the last quarter's rise,
          80,000 less 71,428.57, and takes it back in 2028, when nothing comes off the lot below its cost.
        * The lot that has fallen: less three quarters of 500,000, a loss of 135,000 without an earlier inclusion, so a capital loss,
          of which $3,000 is deducted (§1211(b)). Robin has the rise of the other, 320,000 less 285,714.29.
        """
        for first, second, last, heirs in (
            (self.GAIN, self.LOSS, 25714.29, (8571.43, -8571.43)),
            (self.LOSS, self.GAIN, -3000, (34285.71, -34285.71)),
        ):
            for other in (BOTH, CANADIAN):
                with self.subTest(first=first, other=other):
                    account = lots((*first, 2005), (*second, 2020))
                    spec = moving(account, other=other, died=(2027, 11), heir="heir")
                    found = self.incomes(spec, sells=300000)
                    self.assertAlmostEqual(found["pat", 2026], 250000, places=2)
                    self.assertAlmostEqual(found["pat", 2027], last, places=2)
                    robin = [found.get(("robin", year), 0) for year in (2027, 2028)]
                    for amount, hand in zip(robin, heirs if other == BOTH else (0, 0), strict=True):
                        self.assertAlmostEqual(amount, hand, places=2)

    def test_a_loss_before_an_arrival(self):
        """Sam lives in ZY until June 2026 and in the U.S. from July. The fund's lot below its cost, sold in March, is a loss of a
        non-resident alien, which no U.S. return has (§871(a)(2) taxes no such gain either)."""
        register_stub_countries(self)
        for month, hand in (("2026-07", 0), ("2026-02", -3000)):
            with self.subTest(arrival=month):
                model = _model()
                arrival = [(month, Jurisdiction("US", "TX"))]
                sam = _person(model, "Sam", country="ZY", citizenships=["ZY"], residency=arrival)
                BankAccount(sam, balance=100_000, interest_pct=0.0)
                BrokerageAccount(
                    sam,
                    lots=[Lot(80_000, 160_000, "2020-01")],
                    growth_pct=0.0,
                    dividend_yield_pct=0.0,
                    jurisdiction="ZY",
                )
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    for _ in range(2):
                        model.step()
                    sam.withdraw_from_brokerage_accounts(80_000)
                    model.run()
                self.assertAlmostEqual(model.tax_returns[(2026, sam.unique_id)].total_income, hand, places=2)

    def test_a_sale_of_somebody_who_lives(self):
        """A quarter of the fund is sold in March 2027 for $160,000 and the rest is worth 480,000 in December: 68,571.43 more than
        the basis of 571,428.57, as without a sale. The engine's own gain on the sale has the cost at March's rate."""
        spec = moving(fund(800000, 100000), died=(2028, 12), heir="heir")
        self.assertAlmostEqual(self.incomes(spec, sells=200000)["pat", 2027], 68571.43, places=2)


class TestTheEnginesLots(Case):
    def test_a_lot_that_got_its_value_for_its_cost(self):
        """Each lot stays, and the cost of all of them is a value of the month of the death, whatever system reads it."""
        model = build(
            yaml.safe_dump(moving(lots((400000, 50000, 2005), (400000, 700000, 2020)), late=CANADIAN)), seed=1
        )
        while (model.year, model.month) < (2027, 6):
            model.step()
        (account,) = model.registries.brokerage_accounts.get_all_items()
        before = list(account.lots)
        account.step_up_basis_at_death()
        self.assertEqual([id(lot) for lot in account.lots], [id(lot) for lot in before])
        for lot in account.lots:
            self.assertEqual((lot.cost_basis, lot.acquired_year, lot.acquired_month), (400000, 2026, 6))
            self.assertAlmostEqual(lot_cost(account, lot, "USD"), 320000, places=6)

    def test_what_a_sale_keeps(self):
        """The parts of the lots a sale takes, as they were, for each owner; the ledger's snapshot has them too."""
        spec = moving(lots((400000, 50000, 2005), (400000, 700000, 2020)) | {"joint": True})
        model = build(yaml.safe_dump(spec), seed=1)
        (account,) = model.registries.brokerage_accounts.get_all_items()
        pat, robin = (model.household.people[key] for key in ("pat", "robin"))
        with preserved_income([pat, robin]):
            account.withdraw(500000)
            self.assertEqual([lot.kept for lot in account.lots], [0.75])
            for owner in (pat, robin):
                (sale,) = owner.income.lot_sales
                self.assertEqual((sale.account, sale.share), (account, 0.5))
                taken = [(lot.value, lot.cost_basis, lot.kept) for lot, _ in sale.lots]
                self.assertEqual(taken, [(400000, 50000, 1.0), (100000, 175000, 0.25)])
        self.assertEqual((pat.income.lot_sales, robin.income.lot_sales), ([], []))


class TestAGift(Case):
    def test_a_gift_of_shares(self):
        """CAD 100,000 of the fund given in January 2027 takes an eighth of the basis of 571,428.57 with it: the rest rises from
        500,000 to 560,000. A gift is no sale, and gives no deduction of what was included of it."""
        spec = moving(fund(800000, 100000), died=(2028, 12), heir="heir")
        spec["people"][0]["giving"] = [
            {
                "kind": "donation",
                "id": "gift",
                "charity": "Community Fund",
                "amount_annual": 100000,
                "donation_type": "stock",
                "start_year": 2027,
                "end_year": 2027,
            }
        ]
        self.assertAlmostEqual(self.incomes(spec)["pat", 2027], 60000, places=2)


class TestNetInvestmentIncome(Case):
    """26 CFR §1.1411-10(c)(2)(ii): "Amounts included in gross income under section 1296(a)(1) and amounts allowed as a deduction under
    section 1296(a)(2) are taken into account in determining net gain attributable to the disposition of property for purposes of
    section 1411(c)(1)(A)(iii)"."""

    def test_the_tax(self):
        """Pat's half of a joint fund, on a separate return: 3.8% of the 125,000 above the threshold of 125,000 (§1411(b)(2)). In 2027,
        34,285.71 is below it."""
        spec = moving(fund(800000, 100000, joint=True), other=CANADIAN, died=(2028, 12))
        model = build(yaml.safe_dump(spec), seed=1, checks="strict")
        found = us_returns(model, model.run())
        self.assertAlmostEqual(found["pat", 2026].niit, 4750, places=2)
        self.assertEqual(found["pat", 2027].niit, 0)

    def test_what_counts(self):
        def one(kind, amount, source):
            return IncomeEntry(kind, amount, source=source)

        ordinary = IncomeType.ORDINARY
        entries = [
            one(IncomeType.INTEREST, 10000.0, "bank_interest"),
            one(ordinary, -4000.0, "pfic_mark_to_market"),
            one(ordinary, 700.0, "brokerage_sale"),
            one(ordinary, 50.0, "dividend"),
            one(ordinary, 99999.0, "disability_benefits"),
        ]
        self.assertEqual(net_investment_income(entries), 6750)
        self.assertEqual(net_investment_income(entries[1:3]), 0)


if __name__ == "__main__":
    unittest.main()
