# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""A foreign fund under mark-to-market (IRC §1296) and a death, on the U.S. returns.

* §1296(b) and (c): what was included raises the basis, so the gain on a later sale does not have it again.
* §1296(i) and 26 CFR §1.1296-1(d)(4), of a fund that a U.S. person leaves: "the basis of such stock in the hands of the person so
  acquiring it shall be the adjusted basis of such stock in the hands of the decedent immediately before his death (or, if lesser, the
  basis that would have been determined under section 1014)". What it had risen since the last inclusion is the taker's, if they are
  a U.S. person.
* §1291(e)(2): the basis is the value at the death, by §1014, when the decedent "was a nonresident alien at all times during his
  holding period in the stock". Not that of the half of a joint account that passes to the survivor: 26 CFR §1.1014-2(b)(2) leaves out
  "property not situated in the United States acquired from a nonresident who is not a citizen of the United States".

Everybody lives in Ontario, and a U.S. dollar is 1.4 Canadian ones.
"""

import unittest

from .test_ca_us_citizen_december_sale import fund
from .test_ca_us_citizens_joint_fund import BOTH, CANADIAN, couple, ran, us_returns


def household(
    late: list,
    other: list,
    *accounts: dict,
    sold: float = 0,
    died: tuple = (2027, 6),
    heir: str = "spouse",
    end: int = 2028,
) -> dict:
    """Pat, of the countries of ``late``, sells enough of the fund for ``sold`` in March 2027 and dies. Robin is of ``other``, and has
    the money they need, but for a spouse when there is something to sell the fund for."""
    spec = couple(late, other, *accounts, spending=0, end=end)
    pat, robin = spec["people"]
    pat["accounts"][0]["balance"] = 0
    robin["accounts"][0]["balance"] = 1000 if sold and heir == "spouse" else 1000000
    robin["accounts"][0]["interest_pct"] = 0
    spec["events"] = [{"action": "die", "person": "pat", "at": {"year": died[0], "month": died[1]}}]
    if sold:
        cost = {"action": "one_time_expense", "person": "pat", "amount": sold, "at": {"year": 2027, "month": 3}}
        spec["events"].insert(0, cost)
    if heir != "spouse":
        del spec["relationships"]
        spec["meta"]["accepted_warnings"] += ["unmarried_adults"]
    if heir == "nobody":
        spec["people"].remove(robin)
    return spec


def sold(model, year: int | None = None, month: int | None = None) -> float:
    """What was sold of the fund in the run, or in a month."""
    (account,) = model.registries.brokerage_accounts.get_all_items()
    sales = [entry for entry in model.ledger.entries if entry.from_account == f"BrokerageAccount:{account.unique_id}"]
    return sum(entry.amount for entry in sales if year is None or (entry.year, entry.month) == (year, month))


def rise(model) -> float:
    """What the fund has risen from its cost of 100,000 in the run, with what was sold of it, in U.S. dollars."""
    (account,) = model.registries.brokerage_accounts.get_all_items()
    return (account.balance + sold(model) - 100000) / 1.4


def incomes(spec: dict, *, sells: bool = False) -> dict:
    """The AGI of each U.S. return by person and year. ``sells``: and some of the fund is sold in March 2027."""
    model, result = ran(spec)
    if sells and sold(model, 2027, 3) < 100000:
        raise AssertionError(f"only {sold(model, 2027, 3):,.2f} of the fund was sold")
    return {key: one.agi for key, one in us_returns(model, result).items()}


class TestASaleBeforeTheDeath(unittest.TestCase):
    """2026 has the whole rise of the fund: CAD 700,000. A sale of 2027 adds nothing to it."""

    def test_a_fund_that_no_longer_grows(self):
        for heir, other in (
            ("spouse", CANADIAN),
            ("spouse", BOTH),
            ("heir", CANADIAN),
            ("heir", BOTH),
            ("nobody", BOTH),
        ):
            with self.subTest(heir=heir, other=other):
                found = incomes(household(BOTH, other, fund(800000, 100000), sold=200000, heir=heir), sells=True)
                self.assertAlmostEqual(found["pat", 2026], 500000, places=2)
                self.assertEqual({key: agi for key, agi in found.items() if key[1] > 2026 and abs(agi) > 1}, {})

    def test_a_joint_fund(self):
        """Titled to either of the two: each of them has half of all of it. When Robin is no U.S. person and dies, Pat has Robin's
        half of what is left at its cost, and its rise in 2027."""
        for late in ("pat", "robin"):
            for other in (BOTH, CANADIAN):
                with self.subTest(late=late, other=other):
                    spec = household(BOTH, other, fund(800000, 100000, joint=True), sold=200000)
                    spec["events"][-1]["person"] = late
                    model, result = ran(spec)
                    self.assertGreater(sold(model, 2027, 3), 100000)
                    found = {key: one.agi for key, one in us_returns(model, result).items()}
                    self.assertAlmostEqual(found["pat", 2026], 500000 if other == BOTH else 250000, places=2)
                    later = {key: agi for key, agi in found.items() if key[1] > 2026 and abs(agi) > 1}
                    if late == "robin" and other == CANADIAN:
                        before = sum(sold(model, 2026, m) for m in range(1, 13)) + sum(
                            sold(model, 2027, m) for m in range(1, 7)
                        )
                        # The fund is worth eight times its cost.
                        self.assertAlmostEqual(later.pop(("pat", 2027)), (800000 - before) / 2 * 7 / 8 / 1.4, delta=1)
                    self.assertEqual(later, {})

    def test_a_fund_that_grows(self):
        """All of the rise is on the returns of the two, once. The last return has what the part that was sold had risen in 2027:
        6% a year on some 200,000 for two or three months."""
        model, result = ran(household(BOTH, BOTH, fund(800000, 100000, growth_pct=6), sold=200000, heir="heir"))
        found = {key: one.agi for key, one in us_returns(model, result).items()}
        self.assertAlmostEqual(sum(found.values()), rise(model), delta=1)
        self.assertGreater(found["pat", 2027], 1000)
        self.assertLess(found["pat", 2027], 4000)


class TestWhatTheTakerStartsFrom(unittest.TestCase):
    def test_what_a_citizen_leaves_had_risen(self):
        """To a citizen: the rise since the last inclusion is theirs, all of it when there was none. To somebody who is no U.S.
        person: nobody's."""
        for died, heir in (((2026, 6), "spouse"), ((2026, 6), "heir"), ((2027, 6), "heir")):
            with self.subTest(died=died, heir=heir):
                spec = household(BOTH, BOTH, fund(800000, 100000, growth_pct=6), died=died, heir=heir)
                model, result = ran(spec)
                total = sum(one.agi for one in us_returns(model, result).values())
                self.assertAlmostEqual(total, rise(model), delta=1)
        found = incomes(household(BOTH, CANADIAN, fund(800000, 100000, growth_pct=6), died=(2026, 6), heir="heir"))
        self.assertEqual(sum(found.values()), 0)

    def test_a_fund_worth_less_than_its_basis(self):
        """The basis is then the value: what it lost since the last inclusion is nobody's loss."""
        spec = household(BOTH, BOTH, fund(800000, 100000, growth_pct=-10), heir="heir")
        found = incomes(spec)
        # From the value in June 2027 on it only falls, with no inclusion of the taker's to take back.
        self.assertEqual({key: agi for key, agi in found.items() if key != ("pat", 2026) and abs(agi) > 1}, {})

    def test_what_a_nonresident_alien_leaves(self):
        """Robin, the citizen, starts from the value at the death, but from the cost of Pat's half of a joint fund. Canada lets a
        spouse take over the cost."""
        for accounts, share in (([fund(800000, 100000)], 0), ([fund(800000, 100000, joint=True)], 1)):
            for died in ((2026, 6), (2027, 6)):
                with self.subTest(joint=bool(share), died=died):
                    found = incomes(household(CANADIAN, BOTH, *accounts, died=died))
                    self.assertAlmostEqual(sum(found.values()), share * 700000 / 1.4, delta=1)

    def test_a_sale_of_what_a_nonresident_alien_left(self):
        spec = household(CANADIAN, BOTH, fund(800000, 100000), died=(2026, 6))
        robin = spec["people"][1]
        robin["accounts"][0]["balance"] = 1000
        spec["events"].append(
            {"action": "one_time_expense", "person": "robin", "amount": 300000, "at": {"year": 2028, "month": 3}}
        )
        self.assertAlmostEqual(sum(incomes(spec).values()), 0, delta=1)

    def test_canada_goes_on_from_the_cost(self):
        """The Canadian gains of a survivor who sells are the same whoever is a U.S. citizen: Canada has its own cost."""
        for joint in (False, True):
            gains = {}
            for late, other in ((CANADIAN, CANADIAN), (CANADIAN, BOTH), (BOTH, CANADIAN), (BOTH, BOTH)):
                for dies, taker in (("pat", "robin"), ("robin", "pat"))[: 2 if joint else 1]:
                    spec = household(late, other, fund(800000, 100000, joint=joint), died=(2026, 6), end=2027)
                    spec["events"][0]["person"] = dies
                    spec["people"][1]["accounts"][0]["balance"] = 1000
                    cost = {"action": "one_time_expense", "person": taker, "amount": 100000}
                    spec["events"].append({**cost, "at": {"year": 2027, "month": 3}})
                    model, _ = ran(spec)
                    items = model.household.people[taker].profile("CA").returns[2027].detail.income.items
                    march = sum(one.amount for one in items if one.month == 3 and one.entry.source == "acb_pool")
                    # On the taker's return, 700,000 of gain for each 800,000 sold.
                    gains[dies, str(late), str(other)] = round(march / sold(model, 2027, 3), 4)
            with self.subTest(joint=joint):
                self.assertEqual(set(gains.values()), {0.875}, gains)


if __name__ == "__main__":
    unittest.main()
