# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""The gifts to charities of somebody who died, on their Canadian returns.

Pamphlet P113, "Gifts in the year of death": the final return claims no more than "100% of the deceased individual's net income",
and "any excess can be claimed on the return for the preceding year up to 100% of the deceased individual's net income for that
year".
"""

import unittest

import yaml

from ..api import build
from ..countries.ca.config import CAConfigModel
from ..countries.ca.gifts import saved_the_year_before
from ..countries.ca.t1 import SINGLE, T1Facts, federal_return
from .test_ca_payroll import employee

LAW = CAConfigModel.load_defaults().for_year(2026).this_year


class TestTheYearBefore(unittest.TestCase):
    """What a gift takes off the return of the year before."""

    def saved(self, left: float, **facts) -> float:
        return saved_the_year_before(T1Facts(age=50, **facts), SINGLE, LAW, left)

    def test_by_hand(self):
        """On 90,000, 20,000 saves 14% x 200 + 29% x 19,800 = 5,770 of federal tax and 5.05% x 200 + 11.16% x 19,800 = 2,219.78
        of Ontario's (whose surtax starts above the tax on 90,000)."""
        self.assertAlmostEqual(self.saved(20000, interest=90000), 5770 + 2219.78, places=6)

    def test_beside_what_that_return_claimed(self):
        """The first 200 are used: 20,000 more saves 40.16% of it."""
        self.assertAlmostEqual(self.saved(20000, interest=90000, gifts=1000), 0.4016 * 20000, places=6)

    def test_no_more_than_the_tax(self):
        """At 30,000 the tax is 14% x (30,000 - 16,452) = 1,896.72, and Ontario's 859.06 less the 300 - 259.06 its reduction and
        the credit for low income leave: all of it, but not the health premium."""
        whole = self.saved(30000, interest=30000)
        self.assertGreaterEqual(whole, 1896.72)
        self.assertAlmostEqual(whole, self.saved(25000, interest=30000), places=6)

    def test_the_whole_net_income_is_the_limit(self):
        """1,000,000 of income: 75% is the limit of an ordinary year, 100% of this one."""
        ordinary = federal_return(T1Facts(age=50, interest=1e6, gifts=2e6), SINGLE, LAW.federal, LAW.pensions)
        self.assertEqual(ordinary.gifts_first_tier + ordinary.gifts_above, 750000)
        most = self.saved(1e6, interest=1e6)
        self.assertGreater(most, self.saved(750000, interest=1e6) + 1)
        self.assertEqual(most, self.saved(2e6, interest=1e6))

    def test_nothing_left(self):
        self.assertEqual(self.saved(0, interest=90000), 0)


def giver(*, others: str | None = "heir", given: float = 100000, death: tuple = (2027, 6), start: int = 2027) -> dict:
    """Pat has 1,000,000 at 3% and gives ``given`` in January of ``start``, then dies."""
    bank = {"kind": "bank", "id": "bank", "company": "Community Bank", "balance": 1000000, "interest_pct": 3}
    gift = {"kind": "donation", "id": "gift", "charity": "Community Fund", "amount_annual": given}
    spec = employee(jobs=[], accounts=[bank], giving=[{**gift, "start_year": start, "end_year": start}])
    spec["meta"]["end_year"] = 2028
    spec["meta"]["accepted_warnings"] += ["fixed_growth", "unmarried_adults"]
    spec["economy"] = {"inflation_pct": 0}
    if others is not None:
        own = {**bank, "id": "robin_bank", "balance": 50000, "interest_pct": 0}
        spec["people"].append({**spec["people"][0], "id": "robin", "name": "Robin", "accounts": [own], "giving": []})
    if others == "spouse":
        spec["relationships"] = {"marriages": [{"spouses": ["pat", "robin"]}]}
    spec["events"] = [{"action": "die", "person": "pat", "at": {"year": death[0], "month": death[1]}}]
    return spec


def ran(spec: dict):
    model = build(yaml.safe_dump(spec), seed=1, checks="strict")
    return model, model.run()


def pats(model, year: int):
    return model.household.people["pat"].profile("CA").returns[year]


class TestTheLastReturn(unittest.TestCase):
    def test_the_rest_goes_back_a_year(self):
        """Half a year's interest has little tax, and 100,000 of gifts leave none on either return. What 2026 had paid comes back
        with the last return's balance, whoever settles it."""
        for others in (None, "heir", "spouse"):
            with self.subTest(others):
                model, result = ran(giver(others=others))
                before, last = pats(model, 2026), pats(model, 2027)
                paid = before.detail.federal.tax + before.detail.provincial.tax
                self.assertGreater(paid, 40)
                self.assertEqual(last.detail.federal.tax, 0)
                self.assertAlmostEqual(last.detail.lines["T1-ADJ:refund"], paid, places=2)
                premium = last.detail.provincial.other_taxes
                self.assertAlmostEqual(last.total, premium - paid, places=2)
                self.assertAlmostEqual(last.balance_due, last.total - last.instalments_paid, places=2)
                self.assertIn("the year before", result.explain(2027))

    def test_the_money(self):
        """The heir has it in April 2028, beside the refund of what Pat had paid in instalments."""

        def refunded(qualified: bool) -> float:
            spec = giver()
            spec["people"][0]["giving"][0]["qualified_charity"] = qualified
            model, _ = ran(spec)
            entries = model.ledger.for_year(2028)
            return sum(entry.amount for entry in entries if entry.kind == "tax" and entry.month == 4)

        model, _ = ran(giver())
        tax = pats(model, 2026).total - pats(model, 2026).detail.provincial.other_taxes  # the health premium stays paid
        self.assertAlmostEqual(refunded(True) - refunded(False), tax, places=2)

    def test_a_gift_carried_forward(self):
        """What 2026 left of a gift of that year is claimed there after all."""
        model, _ = ran(giver(given=700000, start=2026))
        # 2026 claimed what brings its tax to zero: there is nothing to give back.
        self.assertNotIn("T1-ADJ:refund", pats(model, 2027).detail.lines)

    def test_a_death_in_the_first_year(self):
        """There is no return of the year before in the run."""
        model, _ = ran(giver(start=2026, death=(2026, 6)))
        self.assertNotIn("T1-ADJ:refund", pats(model, 2026).detail.lines)

    def test_somebody_who_lives(self):
        """An ordinary year's rest goes forward, not back."""
        spec = giver()
        spec["events"] = []
        model, _ = ran(spec)
        self.assertNotIn("T1-ADJ:refund", pats(model, 2027).detail.lines)
        self.assertGreater(
            sum(amount for _, amount in model.household.people["pat"].profile("CA").carried_into(2028).gifts), 0
        )

    def test_a_gift_the_last_return_claims_whole(self):
        model, _ = ran(giver(given=3000, death=(2027, 12)))
        detail = pats(model, 2027).detail
        self.assertAlmostEqual(
            detail.federal.detail.gifts_first_tier + detail.federal.detail.gifts_above, 3000, places=6
        )
        self.assertNotIn("T1-ADJ:refund", detail.lines)


if __name__ == "__main__":
    unittest.main()
